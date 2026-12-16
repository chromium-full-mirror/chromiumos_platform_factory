# Copyright 2024 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
"""Firmware qualification related utils."""

from collections.abc import Mapping, Sequence
import re

from cros.factory.hwid.service.appengine.proto import hwid_api_messages_pb2  # pylint: disable=no-name-in-module
from cros.factory.hwid.v3 import common
from cros.factory.hwid.v3 import database


FirmwareQual = hwid_api_messages_pb2.FirmwareQual


def _GetBundleUUIDsByBuildVersion(
    firmware_quals: Sequence[FirmwareQual],
    ro_main_firmware_comps: Mapping[str, database.ComponentInfo]) -> set[str]:
  bundle_uuids: set[str] = set()
  build_versions = {q.build_version
                    for q in firmware_quals}
  pattern = re.compile(r'(?:google_\w+\.)?(\d+\.\d+\.\d+)', flags=re.I)
  for comp_info in ro_main_firmware_comps.values():
    if not comp_info.bundle_uuids or comp_info.values is None:
      continue
    version = comp_info.values.get('version')
    if not isinstance(version, str):
      continue
    match = pattern.fullmatch(version)
    if match is not None and match.group(1) in build_versions:
      bundle_uuids.update(comp_info.bundle_uuids)
  return bundle_uuids


def PatchFirmwareQualStatus(db: database.WritableDatabase,
                            firmware_quals: Sequence[FirmwareQual]) -> None:
  """Patches support status according to the given firmware quals"""
  bundle_uuids = _GetBundleUUIDsByBuildVersion(
      firmware_quals, db.GetComponents(common.FirmwareComps.RO_MAIN_FIRMWARE))
  for comp_cls in common.FirmwareComps:
    for comp_name, comp_info in db.GetComponents(comp_cls).items():
      if comp_info.status != common.ComponentStatus.unqualified:
        continue
      if bundle_uuids.intersection(comp_info.bundle_uuids):
        db.SetComponentStatus(comp_cls, comp_name,
                              common.ComponentStatus.supported)
