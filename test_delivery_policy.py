import unittest

from delivery_policy import evaluate_delivery_policy


class DeliveryPolicyTests(unittest.TestCase):
    def test_outcome_for_each_container_and_codec_combination(self):
        container_reason = "Delivery requires an MP4 container."
        codec_reason = "Delivery requires H.264 video."
        cases = (
            ("mp4", "h264", "ready", ()),
            ("mov", "h264", "needs_review", (container_reason,)),
            ("mp4", "prores", "needs_review", (codec_reason,)),
            ("mov", "prores", "needs_review", (container_reason, codec_reason)),
        )
        for container, codec, status, reasons in cases:
            with self.subTest(container=container, codec=codec):
                outcome = evaluate_delivery_policy(container, codec)
                self.assertEqual(outcome.ruleset, "web-delivery-v1")
                self.assertEqual(outcome.status, status)
                self.assertEqual(outcome.reasons, reasons)
