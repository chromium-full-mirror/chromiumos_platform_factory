# Copyright 2018 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
"""Handler for ingestion."""

import collections
from collections.abc import Collection, Mapping
import json
import logging

from google.cloud import tasks

from cros.factory.hwid.service.appengine import api_connector
from cros.factory.hwid.service.appengine import auth
from cros.factory.hwid.service.appengine.data import config_data as config_data_module
from cros.factory.hwid.service.appengine.hwid_api_helpers import common_helper
from cros.factory.hwid.service.appengine import hwid_repo
from cros.factory.hwid.service.appengine import memcache_adapter
from cros.factory.hwid.service.appengine import payload_management
from cros.factory.hwid.service.appengine.proto import ingestion_pb2  # pylint: disable=no-name-in-module
from cros.factory.hwid.service.appengine import vpg_config_manager
from cros.factory.hwid.v3 import filesystem_adapter
from cros.factory.hwid.v3 import name_pattern_adapter
from cros.factory.probe_info_service.app_engine import protorpc_utils


GOLDENEYE_MEMCACHE_NAMESPACE = 'SourceGoldenEye'
BOARD_BATCH_SIZE = 5
CID_BATCH_SIZE = 200


def EnqueueAppEngineTask(
    cloud_project: str,
    project_region: str,
    queue_name: str,
    relative_uri: str,
    body: bytes,
) -> None:
  """Enqueues a task to Cloud Tasks targeting App Engine."""
  client = tasks.CloudTasksClient()
  parent = client.queue_path(
      cloud_project,
      project_region,
      queue_name,
  )
  task = {
      'app_engine_http_request': {
          'http_method': 'POST',
          'relative_uri': relative_uri,
          'body': body,
          'headers': {
              'Content-Type': 'application/octet-stream',
          },
      },
  }
  client.create_task(parent=parent, task=task)


_HWIDIngestionProtoRPCShardBase = protorpc_utils.CreateProtoRPCServiceShardBase(
    'HwidIngestionProtoRPCShardBase',
    ingestion_pb2.DESCRIPTOR.services_by_name['HwidIngestion'])


# yapf: disable
class SyncNameMappingRPCProvider(_HWIDIngestionProtoRPCShardBase):  # type: ignore #TODO(b/338318729) Fixit! # pylint: disable=line-too-long
  # yapf: enable

  @classmethod
  def CreateInstance(cls, config, config_data=config_data_module.CONFIG,
                     task_enqueuer=None):
    """Creates RPC service instance."""
    return cls(api_connector.HWIDAPIConnector(), config, config_data,
               task_enqueuer)

  def __init__(
      self,
      hwid_api_connector,
      config,
      config_data,
      task_enqueuer,
      *args,
      **kwargs,
  ):
    super().__init__(*args, **kwargs)
    self._config = config
    self._config_data = config_data
    self._task_enqueuer = task_enqueuer or EnqueueAppEngineTask
    self.hwid_action_manager = config.hwid_action_manager
    self.decoder_data_manager = config.decoder_data_manager
    self.hwid_api_connector = hwid_api_connector
    self.hwid_data_cachers = config.hwid_data_cachers
    self._get_cid_acceptor = name_pattern_adapter.GetCIDAcceptor()

  def _ListComponentIDs(self) -> Mapping[int, Collection[str]]:
    """Lists all component IDs in HWID database.

    Returns:
      A mapping of {cid: list of projects} where HWID DB of the project contains
      the CID.
    """
    np_adapter = name_pattern_adapter.NamePatternAdapter()

    def _ResolveComponentIds(comp_cls, comps) -> Collection[int]:
      comp_ids = set()
      pattern = np_adapter.GetNamePattern(comp_cls)
      for comp_name in comps:
        name_info = pattern.Matches(comp_name)
        cid = name_info.Provide(self._get_cid_acceptor)
        if cid is not None:
          comp_ids.add(cid)
      return comp_ids

    cid_proj_mapping = collections.defaultdict(set)
    for project in self.hwid_action_manager.ListProjects():
      action = self.hwid_action_manager.GetHWIDAction(project)
      for comp_cls, comps in action.GetComponents().items():
        for cid in _ResolveComponentIds(comp_cls, comps):
          cid_proj_mapping[cid].add(project)

    return cid_proj_mapping

  def _DispatchCidBatchTasks(
      self, cid_proj_mapping: Mapping[int, Collection[str]]) -> None:
    items = sorted(cid_proj_mapping.items())
    queue_name = self._config_data.dedicated_queue_name.get(
        'SyncNameMapping', self._config_data.queue_name)
    for i in range(0, len(items), CID_BATCH_SIZE):
      batch = items[i:i + CID_BATCH_SIZE]
      task_request = ingestion_pb2.SyncNameMappingRequest(
          cid_projects={
              cid: ingestion_pb2.ProjectList(projects=sorted(projs))
              for cid, projs in batch
          })
      self._task_enqueuer(
          cloud_project=self._config_data.cloud_project,
          project_region=self._config_data.project_region,
          queue_name=queue_name,
          relative_uri='/_ah/stubby/HwidIngestion.SyncNameMapping',
          body=task_request.SerializeToString(),
      )

  @protorpc_utils.ProtoRPCServiceMethod
  @auth.RpcCheck
  def SyncNameMapping(self, request):
    """Sync name mapping from chromeos-hwid repo

    In normal circumstances the cron job triggers the refresh hourly, however it
    can be triggered by admins.  The actual work is done by the default
    background task queue.

    The task queue POSTs back into this handler to do the actual work.

    This handler will scan all component IDs in HWID DB and query HWID API to
    get AVL name mapping, then store them to datastore.
    """
    if not request.cid_projects:
      cid_proj_mapping = self._ListComponentIDs()
      self.decoder_data_manager.DeleteMissingAVLNameMappings(
          set(cid_proj_mapping))
      self._DispatchCidBatchTasks(cid_proj_mapping)
      return ingestion_pb2.SyncNameMappingResponse(
          msg='CID sync tasks dispatched.')

    comp_ids = list(request.cid_projects)
    avl_name_mapping = self.hwid_api_connector.GetAVLNameMapping(comp_ids)

    logging.info('Got %d AVL names from HWID API.', len(avl_name_mapping))
    touched_cids = self.decoder_data_manager.SyncAVLNameMapping(
        avl_name_mapping, comp_ids)
    affected_projs: set[str] = set()
    for touched_cid in touched_cids:
      affected_projs.update(request.cid_projects[touched_cid].projects)

    for affected_proj in affected_projs:
      logging.info(
          'Caches of HWID data of project %r is out-of-date, clear now.',
          affected_proj)
      for hwid_data_cacher in self.hwid_data_cachers:
        hwid_data_cacher.ClearCache(affected_proj)

    return ingestion_pb2.SyncNameMappingResponse()


# yapf: disable
class IngestionRPCProvider(_HWIDIngestionProtoRPCShardBase):  # type: ignore #TODO(b/338318729) Fixit! # pylint: disable=line-too-long
  # yapf: enable

  @classmethod
  def CreateInstance(cls, config, config_data, task_enqueuer=None):
    """Creates RPC service instance."""
    return cls(config, config_data, task_enqueuer)

  def __init__(self, config, config_data, task_enqueuer, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self._config = config
    self._config_data = config_data
    self._task_enqueuer = task_enqueuer or EnqueueAppEngineTask
    self.hwid_action_manager = config.hwid_action_manager
    self.hwid_db_data_manager = config.hwid_db_data_manager
    self.decoder_data_manager = config.decoder_data_manager
    self.hwid_repo_manager = config.hwid_repo_manager
    self.goldeneye_filesystem = config.goldeneye_filesystem
    self.vpg_targets_data_manager = config.vpg_targets_data_manager
    self.vp_manager = payload_management.VerificationPayloadManager(
        config.vp_cl_upload_manager, self.hwid_action_manager, config_data,
        self.decoder_data_manager, self.vpg_targets_data_manager)
    self.hsp_manager = payload_management.HWIDSelectionPayloadManager(
        config.hsp_cl_upload_manager, self.hwid_action_manager, config_data)
    self.rmad_payload_manager = (
        payload_management.RMADFeatureEnabledDevicesPayloadManager(
            config.rmad_payload_cl_upload_manager, self.hwid_action_manager,
            config_data))
    self.vpg_config_manager = vpg_config_manager.VPGConfigManager(
        config.dlm_product_manager, config.vpg_config_cl_upload_manager,
        self.hwid_action_manager, config_data.is_prod_env())

  def _UpdatePayloads(self, payload_manager: payload_management.PayloadManager,
                      dryrun: bool, limit_models: Collection[str],
                      force_update: bool, live_hwid_repo: hwid_repo.HWIDRepo,
                      skip_model_check: bool = False) -> Mapping[str, str]:
    board_result = payload_manager.Update(
        dryrun,
        limit_models,
        force_update,
        live_hwid_repo,
        skip_model_check,
    )
    return {
        board: result.payload_hash
        for board, result in board_result.items()
    }

  def _DispatchBoardBatchTasks(
      self,
      all_metadata: Collection[hwid_repo.HWIDDBMetadata],
      force_push: bool,
  ) -> None:
    boards = sorted({m.board_name
                     for m in all_metadata})
    queue_name = self._config_data.dedicated_queue_name.get(
        'IngestHwidDb', self._config_data.queue_name)
    for i in range(0, len(boards), BOARD_BATCH_SIZE):
      batch = boards[i:i + BOARD_BATCH_SIZE]
      task_request = ingestion_pb2.IngestHwidDbRequest(
          limit_boards=batch,
          force_push=force_push,
          is_board_batch_task=True,
      )
      self._task_enqueuer(
          cloud_project=self._config_data.cloud_project,
          project_region=self._config_data.project_region,
          queue_name=queue_name,
          relative_uri='/_ah/stubby/HwidIngestion.IngestHwidDb',
          body=task_request.SerializeToString(),
      )

  @protorpc_utils.ProtoRPCServiceMethod
  @auth.RpcCheck
  def IngestHwidDb(self, request):
    """Handle update of possibly new yaml files.

    In normal circumstances the cron job triggers the refresh hourly, however it
    can be triggered by admins.  The actual work is done by the default
    background task queue.

    The task queue POSTs back into this handler to do the actual work.

    Refreshing the data regularly take just over the 60 second timeout for
    interactive requests.  Using a task process extends this deadline to 10
    minutes which should be more than enough headroom for the next few years.
    """
    # Force use of limit_models and limit_boards without any model support
    # check. (e2e test only)
    skip_model_check = request.skip_model_check
    if skip_model_check and self._config_data.is_prod_env():
      raise protorpc_utils.ProtoRPCException(
          protorpc_utils.RPCCanonicalErrorCode.INVALID_ARGUMENT,
          detail='skip_model_check can not be True in production.')

    # Limit projects for ingestion (e2e test only or cron fan-out).
    limit_models = set(request.limit_models)
    limit_boards = set(request.limit_boards)
    # The following three flags are mutually exclusive.
    is_board_batch_task = request.is_board_batch_task
    is_main_cron_task = not (is_board_batch_task or limit_models or
                             limit_boards)
    is_e2e = not is_main_cron_task and not is_board_batch_task

    force_push = request.force_push
    dryrun_upload = self._config_data.dryrun_upload and not force_push

    live_hwid_repo = self.hwid_repo_manager.GetLiveHWIDRepo()
    try:
      all_hwid_db_metadata_list = live_hwid_repo.ListHWIDDBMetadata()
      if is_main_cron_task:
        self.hwid_db_data_manager.DeleteMissingProjects(
            all_hwid_db_metadata_list)
        self.vpg_targets_data_manager.RefreshVpgTargets()
        self._DispatchBoardBatchTasks(all_hwid_db_metadata_list, force_push)
        return ingestion_pb2.IngestHwidDbResponse(
            msg='Board ingestion tasks dispatched.')

      hwid_db_metadata_list = [
          x for x in all_hwid_db_metadata_list
          if (not limit_models or x.name in limit_models) and
          (not limit_boards or x.board_name in limit_boards)
      ]
      limit_models = set(x.name for x in hwid_db_metadata_list)

      if not hwid_db_metadata_list:
        logging.error('No model meets the limit.')
        raise protorpc_utils.ProtoRPCException(
            protorpc_utils.RPCCanonicalErrorCode.INTERNAL,
            detail='No model meets the limit.') from None

      self.hwid_db_data_manager.UpdateProjectsByRepo(live_hwid_repo,
                                                     hwid_db_metadata_list)

    except hwid_repo.HWIDRepoError as ex:
      logging.error('Got exception from HWID repo: %r.', ex)
      raise protorpc_utils.ProtoRPCException(
          protorpc_utils.RPCCanonicalErrorCode.INTERNAL,
          detail='Got exception from HWID repo.') from None

    self.hwid_action_manager.ReloadMemcacheCacheFromFiles(
        limit_models=list(limit_models) if limit_models else None)

    # Skip if env is local (dev)
    if self._config_data.env == 'dev':
      return ingestion_pb2.IngestHwidDbResponse(msg='Skip for local env')

    response = ingestion_pb2.IngestHwidDbResponse()
    force_update = is_e2e
    vp_payload_hash = self._UpdatePayloads(
        self.vp_manager,
        dryrun_upload,
        limit_models,
        force_update,
        live_hwid_repo,
        skip_model_check,
    )
    hsp_payload_hash = self._UpdatePayloads(
        self.hsp_manager,
        dryrun_upload,
        limit_models,
        force_update,
        live_hwid_repo,
        skip_model_check,
    )
    rmad_payload_hash = self._UpdatePayloads(
        self.rmad_payload_manager,
        dryrun_upload,
        limit_models,
        force_update,
        live_hwid_repo,
        skip_model_check,
    )
    if is_e2e:
      # Reply payload hash (e2e test only).
      response.payload_hash.update(vp_payload_hash)
      response.hwid_selection_payload_hash.update(hsp_payload_hash)
      response.rmad_feature_enabled_devices_payload_hash.update(
          rmad_payload_hash)
    logging.info('Ingestion complete.')
    return response

  @protorpc_utils.ProtoRPCServiceMethod
  @auth.RpcCheck
  def IngestDevicesVariants(self, request):
    """Retrieve the file, parse and save the project to HWID regexp mapping."""
    del request  # unused

    try:
      memcache = memcache_adapter.MemcacheAdapter(
          namespace=GOLDENEYE_MEMCACHE_NAMESPACE)
      all_devices_json = self.goldeneye_filesystem.ReadFile('all_devices.json')
      parsed_json = json.loads(all_devices_json)

      regexp_to_device = []

      for device in parsed_json['devices']:
        regexp_to_project = []
        for board in device.get('boards', []):
          regexp_to_project.append(
              (board['hwid_match'], board['public_codename']))
          logging.info('Board: %s',
                       (board['hwid_match'], board['public_codename']))

        if device['hwid_match']:  # only allow non-empty patterns
          regexp_to_device.append(
              (device['hwid_match'], device['public_codename'],
               regexp_to_project))

          logging.info('Device: %s',
                       (device['hwid_match'], device['public_codename']))
        else:
          logging.warning('Empty pattern: %s',
                          (device['hwid_match'], device['public_codename']))

      memcache.Put('regexp_to_device', regexp_to_device)
    except filesystem_adapter.FileSystemAdapterException:
      logging.exception('Missing all_devices.json file during refresh.')
      raise protorpc_utils.ProtoRPCException(
          protorpc_utils.RPCCanonicalErrorCode.INTERNAL,
          detail='Missing all_devices.json file during refresh.') from None

    return ingestion_pb2.IngestDevicesVariantsResponse()

  @protorpc_utils.ProtoRPCServiceMethod
  @auth.RpcCheck
  def IngestVpgTargets(
      self, request: ingestion_pb2.IngestVpgTargetsRequest
  ) -> ingestion_pb2.IngestVpgTargetsResponse:
    """Update vpg_targets.yaml."""
    del request  # unused

    # Only upload CL for production.
    dryrun_upload = not self._config_data.is_prod_env()
    live_hwid_repo = self.hwid_repo_manager.GetLiveHWIDRepo()

    try:
      self.vpg_config_manager.Update(dryrun_upload, live_hwid_repo)
    except vpg_config_manager.VPGConfigGenerationException as ex:
      raise common_helper.ConvertExceptionToProtoRPCException(ex) from None

    return ingestion_pb2.IngestVpgTargetsResponse()
