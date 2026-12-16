# Copyright 2023 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
"""Classes for config data and the data-only config singleton."""

from __future__ import annotations

from collections.abc import Sequence
import os
from typing import NamedTuple

import yaml

from cros.factory.hwid.service.appengine import hwid_repo
from cros.factory.utils import file_utils
from cros.factory.utils import type_utils


DEFAULT_CONFIGURATION = {
    'env': 'dev',
    'bucket': 'chromeoshwid-staging',
    # Allow unauthenticated access when running a local dev server and
    # during tests.
    'ge_bucket': 'chromeos-build-release-console-staging',
    'hwid_repo_branch': 'stabilize-15251.B',
    'project_region': '',
    'queue_name': '',
    'dedicated_queue_name': {},
    'hwid_api_endpoint': ''
}

_RESOURCE_DIR = os.path.join(
    os.path.dirname(os.path.realpath(__file__)), '..', '..', '..', '..', '..',
    '..', 'resource')

PATH_TO_APP_CONFIGURATIONS_FILE = os.path.join(_RESOURCE_DIR,
                                               'configurations.yaml')


class CLSetting(NamedTuple):
  review_host: str
  repo_host: str
  project: str
  prefix: str
  branch: str | None = None
  topic: str | None = None
  hashtags: Sequence[str] | None = None


class AVLMetadataSetting(NamedTuple):
  dryrun_upload: bool
  cl_setting: CLSetting
  secret_var_namespace: str
  avl_metadata_topic: str
  avl_metadata_cl_ccs: Sequence[str] | None = None

  @classmethod
  def CreateInstance(
      cls, dryrun_upload: bool, secret_var_namespace: str,
      avl_metadata_topic: str,
      avl_metadata_cl_ccs: Sequence[str] | None
  ) -> AVLMetadataSetting:
    """Creates a setting of AVLMetadata for creating new CLs.

    Args:
      dryrun_upload: True if no CL will be created.
      avl_metadata_topic: A str of topic set to the created CL.
      avl_metadata_cl_ccs: An optional list of CCs set to the created CL.

    Returns:
      A AVLMetadataSetting instance with corresponding settings.
    """
    return cls(
        dryrun_upload=dryrun_upload,
        cl_setting=CLSetting(review_host=hwid_repo.INTERNAL_REPO_REVIEW_URL,
                             repo_host=hwid_repo.INTERNAL_REPO_URL,
                             project='chromeos/platform/tast-tests-private',
                             prefix='vars/', branch=None),
        secret_var_namespace=secret_var_namespace,
        avl_metadata_topic=avl_metadata_topic,
        avl_metadata_cl_ccs=avl_metadata_cl_ccs,
    )


def CreateVerificationPayloadSettings(board: str) -> CLSetting:
  """Create a repo setting for specific board.

  Args:
    board: The board name

  Returns:
    A CLSetting instance with corresponding settings.
  """
  return CLSetting(review_host=hwid_repo.INTERNAL_REPO_REVIEW_URL,
                   repo_host=hwid_repo.INTERNAL_REPO_URL,
                   project=f'chromeos/overlays/overlay-{board.lower()}-private',
                   prefix=f'chromeos-base/racc-config-{board.lower()}/files/',
                   branch=None,
                   topic='racc-verification-payload-automated-sync', hashtags=[
                       f'racc-verification-payload-{board.lower()}'
                   ])


def CreateHWIDSelectionPayloadSettings(board: str) -> CLSetting:
  """Create a repo setting of HWID selection payload for specific board.

  Args:
    board: The board name

  Returns:
    A CLSetting instance with corresponding settings.
  """
  return CLSetting(review_host=hwid_repo.INTERNAL_REPO_REVIEW_URL,
                   repo_host=hwid_repo.INTERNAL_REPO_URL,
                   project=f'chromeos/overlays/overlay-{board.lower()}-private',
                   prefix='chromeos-base/feature-management-bsp/files/',
                   branch=None, topic='hwid-selection-payload-automated-sync',
                   hashtags=[f'hwid-selection-payload-{board.lower()}'])


def CreateRMADFeatureEnabledDevicesPayloadSettings(board: str) -> CLSetting:
  """Create a repo setting of rmad's feature enabled devices payload.

  Args:
    board: The board name

  Returns:
    A CLSetting instance with corresponding settings.
  """
  board = board.lower()
  cl_topic = 'rmad-feature-enabled-devices-automated-sync'
  return CLSetting(review_host=hwid_repo.INTERNAL_REPO_REVIEW_URL,
                   repo_host=hwid_repo.INTERNAL_REPO_URL,
                   project=f'chromeos/overlays/overlay-{board}-private',
                   prefix=f'chromeos-base/rmad-config-{board}/files/rmad',
                   branch=None, topic=cl_topic, hashtags=[
                       f'rmad-feature-enabled-devices-{board}'
                   ])


def CreateVPGTargetsSettings() -> CLSetting:
  """Create a repo setting of verification payload generator configuration file.

  Returns:
    A CLSetting instance with corresponding settings.
  """
  return CLSetting(review_host=hwid_repo.INTERNAL_REPO_REVIEW_URL,
                   repo_host=hwid_repo.INTERNAL_REPO_URL,
                   project='chromeos/platform/factory-private',
                   prefix='config/hwid/service/appengine/', branch=None,
                   topic='vpg-targets-automated-sync', hashtags=None)


class Config:
  """Config for AppEngine environment.

  Attributes:
    cloud_project: The cloud project of the service.
    env: The deployment environment.
    dryrun_upload: A bool indicating whether the CL upload process is dryrun (
        just logging without actually create one) or not.
    project_region: The project region used in cloud tasks.
    queue_name: The queue name used in cloud tasks.
    hwid_repo_branch: The branch of HWID repo used in this service.
    unverified_cl_ccs: The emails which will be CC'd when there is an
        unverificed CL created.
    client_allowlist: The accounts who have permission to directly make stubby
        calls to the service.
    hwid_api_endpoint: The endpoint of HWID API.
  """

  def __init__(self, config_path=PATH_TO_APP_CONFIGURATIONS_FILE):
    self.cloud_project = os.environ.get('GOOGLE_CLOUD_PROJECT')
    try:
      confs = yaml.safe_load(file_utils.ReadFile(config_path))
      conf = confs[self.cloud_project or 'local']
    except (KeyError, OSError, IOError):
      conf = DEFAULT_CONFIGURATION

    self.env = conf['env']
    self.vpg_keys = conf.get('vpg_keys', [])
    self.dryrun_upload = conf.get('dryrun_upload', True)
    self.project_region = conf['project_region']
    self.queue_name = conf['queue_name']
    self.dedicated_queue_name = conf.get('dedicated_queue_name', {})
    # Setting this config empty means the branch HEAD tracks.
    self.hwid_repo_branch = conf['hwid_repo_branch']
    self.unverified_cl_ccs = conf.get('unverified_cl_ccs', [])
    self.client_allowlist = conf.get('client_allowlist', [])
    self.hwid_api_endpoint = conf['hwid_api_endpoint']
    self.cq_count_over_limit_cl_reviewers = conf.get(
        'cq_count_over_limit_cl_reviewers', [])
    self.payload_bot_reviewer = conf.get('payload_bot_reviewer', '')

  def is_prod_env(self) -> bool:
    return self.env == 'prod'


CONFIG = type_utils.LazyObject(Config)
