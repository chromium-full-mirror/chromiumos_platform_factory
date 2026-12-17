#!/usr/bin/env python3
# Copyright 2017 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

import unittest
from unittest import mock

from cros.factory.hwid.v3 import base32
from cros.factory.hwid.v3 import base8192
from cros.factory.hwid.v3 import common
from cros.factory.hwid.v3 import identity
from cros.factory.hwid.v3.identity import Identity


_BASE32 = common.EncodingScheme.base32
_BASE8192 = common.EncodingScheme.base8192


class GetImageIdFromBinaryString(unittest.TestCase):
  def testNormal(self):
    self.assertEqual(0, identity.GetImageIdFromBinaryString('000001'))
    self.assertEqual(1, identity.GetImageIdFromBinaryString('000011'))
    self.assertEqual(2, identity.GetImageIdFromBinaryString('000101'))

  def testStringTooShort(self):
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromBinaryString, '')

  def testBadChar(self):
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromBinaryString, '002112')


class GetImageIdFromEncodedStringTest(unittest.TestCase):
  def testNormal(self):
    self.assertEqual(0, identity.GetImageIdFromEncodedString('PROJ ACK'))
    self.assertEqual(1, identity.GetImageIdFromEncodedString('PROJ BCK'))
    self.assertEqual(2, identity.GetImageIdFromEncodedString('PROJ CCK'))
    self.assertEqual(
        2, identity.GetImageIdFromEncodedString('PROJ 0-8-40-0 CCK'))

  def testStringTooShort(self):
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromEncodedString, '')
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromEncodedString, 'PROJ')
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromEncodedString, 'PROJ    ')

  def testBadHeaderChar(self):
    self.assertRaises(
        common.HWIDException, identity.GetImageIdFromEncodedString, 'PROJ 888')


class _Sample(dict):
  _ARGS = ['encoded_string', 'project', 'encoding_pattern_index', 'image_id',
           'components_bitset', 'encoding_scheme', 'brand_code',
           'encoded_configless']

  def __init__(self, *args):
    super().__init__(
        {attr_name: args[idx]
         for idx, attr_name in enumerate(self._ARGS)})

# Encoding and decoding both work on following samples.
_SAMPLES = [
    _Sample('PROJ-ZZCR ERVY-KD', 'PROJ', 0, 4, '100011010111', _BASE32,
            'ZZCR', None),
    _Sample('PROJ-ZZCR GR3L-QJH', 'PROJ', 0, 6, '1000111011010111', _BASE32,
            'ZZCR', None),
    _Sample('PROJ-ZZCR E6N-O7X', 'PROJ', 0, 4, '100011010111', _BASE8192,
            'ZZCR', None),
    _Sample('PROJ-ZZCR G6O-29A-A4S', 'PROJ', 0, 6, '1000111011010111',
            _BASE8192, 'ZZCR', None),
    _Sample('PROJ-ZZCR 0-8-3A-80 G6O-29A-A8L', 'PROJ', 0, 6,
            '1000111011010111', _BASE8192, 'ZZCR', '0-8-3A-80')]

# The following samples can only be decoded.
_LEGACY_SAMPLES = [
    _Sample('PROJ ERVY-5O', 'PROJ', 0, 4, '100011010111', _BASE32,
            None, None),
    _Sample('PROJ GR3L-QK4', 'PROJ', 0, 6, '1000111011010111', _BASE32,
            None, None),
    _Sample('PROJ E6N-O42', 'PROJ', 0, 4, '100011010111', _BASE8192,
            None, None),
    _Sample('PROJ G6O-29A-A8M', 'PROJ', 0, 6, '1000111011010111',
            _BASE8192, None, None),
]


class _AbstractIdentityGeneratorTest:
  NEEDED_ARGS = []

  def testSuccess(self):
    for sample in _SAMPLES:
      self.CheckMatch(sample)

  def doTestInvalid(self, reference_sample, expected_regex=None, **kwargs):
    sample = {key: reference_sample[key]
              for key in reference_sample if key in self.NEEDED_ARGS}
    sample.update(kwargs)
    if expected_regex:
      # yapf: disable
      self.assertRaisesRegex(common.HWIDException, expected_regex,  # type: ignore #TODO(b/338318729) Fixit! # pylint: disable=line-too-long
      # yapf: enable
                             self.GenerateIdentity, **sample)
    else:
      # yapf: disable
      self.assertRaises(common.HWIDException, self.GenerateIdentity, **sample)  # type: ignore #TODO(b/338318729) Fixit! # pylint: disable=line-too-long
      # yapf: enable

  def CheckMatch(self, sample):
    reference_identity = Identity(
        **{key: sample[key] for key in sample if key != 'encoding_scheme'})

    generated_identity = self.GenerateIdentity(
        **{key: sample[key] for key in sample if key in self.NEEDED_ARGS})

    # yapf: disable
    self.assertEqual(reference_identity, generated_identity)  # type: ignore #TODO(b/338318729) Fixit! # pylint: disable=line-too-long
    # yapf: enable

  def GenerateIdentity(self, **kwargs):
    raise NotImplementedError


class IdentityGenerateFromBinaryStringTest(unittest.TestCase,
                                           _AbstractIdentityGeneratorTest):
  NEEDED_ARGS = ['encoding_scheme', 'project', 'encoding_pattern_index',
                 'image_id', 'components_bitset', 'brand_code',
                 'encoded_configless']

  def GenerateIdentity(self, **kwargs):
    return Identity.GenerateFromBinaryString(**kwargs)

  def testBadEncodingScheme(self):
    # Either base32 or base8192.
    self.doTestInvalid(_SAMPLES[0], encoding_scheme='xxx')

  def testBadProject(self):
    # Should be a non-empty string contains only alphanumerics in upper case.
    self.doTestInvalid(_SAMPLES[0], project='')
    self.doTestInvalid(_SAMPLES[0], project='proj')

  def testBadEncodePatternIndex(self):
    # The encoding_pattern_index is either 0 or 1.
    self.doTestInvalid(_SAMPLES[0], encoding_pattern_index=-1)
    self.doTestInvalid(_SAMPLES[0], encoding_pattern_index=2)
    self.doTestInvalid(_SAMPLES[0], encoding_pattern_index=3)

  def testBadImageId(self):
    # The range of the image_id is 0~15.
    self.doTestInvalid(_SAMPLES[0], image_id=16)
    self.doTestInvalid(_SAMPLES[0], image_id=99)

  def testBadComponentsBitset(self):
    # The last bit should be zero.
    self.doTestInvalid(_SAMPLES[0], components_bitset='0010100010')

    # The binary string should contains only '0's and '1's.
    self.doTestInvalid(_SAMPLES[0], components_bitset='0010200010')

  def testEncodeValueError(self):
    for sample, base_cls in ((_SAMPLES[0], base32.Base32),
                             (_SAMPLES[2], base8192.Base8192)):
      with mock.patch.object(base_cls, 'Encode', side_effect=ValueError):
        self.doTestInvalid(
            sample, expected_regex=r'The given bit_payload .* is invalid\.')


class IdentityGenerateFromEncodedStringTest(unittest.TestCase,
                                            _AbstractIdentityGeneratorTest):
  NEEDED_ARGS = ['encoding_scheme', 'encoded_string']

  def GenerateIdentity(self, **kwargs):
    return Identity.GenerateFromEncodedString(**kwargs)

  def testDecodeLegacyEncodedString(self):
    for sample in _LEGACY_SAMPLES:
      self.CheckMatch(sample)

  def testBadEncodingScheme(self):
    # Either base32 or base8192.
    self.doTestInvalid(_SAMPLES[0], encoding_scheme='xxx')

  def testBadEncodedString(self):
    # Bad project name.
    self.doTestInvalid(_SAMPLES[0], encoded_string='PROj-ZZCR ERVY-AL')

    # No project name.
    self.doTestInvalid(_SAMPLES[0], encoded_string='ERVY-5O')

    # Bad checksum.
    self.doTestInvalid(_SAMPLES[0], encoded_string='PROJ-ZZCR ERVY-XX')

    # components_bitset not ends with 1.
    self.doTestInvalid(_SAMPLES[0], encoded_string='PROJ-ZZCR XACO')

  def testMistypeEncodedString(self):
    encoded_string = 'PROJ-ZZCR E6N-07X'
    expected_regex = (r'HWID encoded string only allows \[A-Z2-9\]\. Do you '
                      r'mean "PROJ-ZZCR E6N-O7X"\?')
    self.doTestInvalid(_SAMPLES[2], expected_regex=expected_regex,
                       encoded_string=encoded_string)

  def testBadEncodedComponentsLength(self):
    # Valid checksums but invalid base8192 lengths (len(components) % 3 != 1).
    for encoded_string, components in (('PROJ-ZZCR AB-5V', 'AB'),
                                       ('PROJ-ZZCR ABC-3O', 'ABC')):
      self.doTestInvalid(
          _SAMPLES[2],
          expected_regex=rf"The given encoded_components '{components}' is "
          r'invalid\.', encoded_string=encoded_string)

  def testBadEncodedComponentsChars(self):
    # Valid checksums and lengths, but invalid alphabet characters.
    for sample, encoded_string, components in (
        (_SAMPLES[0], 'PROJ-ZZCR A8AA-BC', 'A8AA'),
        (_SAMPLES[2], 'PROJ-ZZCR AAA-A95', 'AAAA'),
        (_SAMPLES[2], 'PROJ-ZZCR 82A-A9C', '82AA'),
    ):
      self.doTestInvalid(
          sample,
          expected_regex=rf"The given encoded_components '{components}' is "
          r'invalid\.', encoded_string=encoded_string)


class EncodePrefixAndBitPayloadTest(unittest.TestCase):

  def testBase8192(self):
    actual_hwid = identity.EncodePrefixAndBitPayload(
        _BASE8192, 'THEPROJNAME', brand_code='ABCD',
        bit_payload='00101 110 1'.replace(' ', ''))

    self.assertEqual(actual_hwid, 'THEPROJNAME-ABCD F8Q-A66')

  def testInvalidBitPayload(self):
    with self.assertRaisesRegex(common.HWIDException,
                                r"The given bit_payload '00101abc' is "
                                r'invalid\.'):
      identity.EncodePrefixAndBitPayload(_BASE8192, 'THEPROJNAME',
                                         brand_code='ABCD',
                                         bit_payload='00101abc')

  def testEncodeValueError(self):
    with mock.patch.object(base8192.Base8192, 'Encode', side_effect=ValueError):
      with self.assertRaisesRegex(common.HWIDException,
                                  r'The given bit_payload .* is invalid\.'):
        identity.EncodePrefixAndBitPayload(_BASE8192, 'THEPROJNAME',
                                           brand_code='ABCD',
                                           bit_payload='001011101')


if __name__ == '__main__':
  unittest.main()
