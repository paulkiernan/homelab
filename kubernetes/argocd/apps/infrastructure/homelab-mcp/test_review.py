"""Offline rollout and privilege regressions for the rendered site policy."""

import copy
import unittest

import review


class SiteReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sites = {app: review.render("origin/main", app) for app in review.SITES}

    def setUp(self):
        self.before = self.sites["gibson"]
        self.after = copy.deepcopy(self.before)
        self.spec = next(obj["spec"] for obj in self.after.values() if obj["kind"] == "Deployment")
        self.pod = self.spec["template"]["spec"]

    def test_all_rendered_sites(self):
        for resources in self.sites.values():
            self.assertTrue(resources)
            self.assertEqual(review.compare(resources, resources), [])

    def test_rollout(self):
        self.spec["replicas"] += 1
        container = self.pod["containers"][0]
        container["image"] = container["image"].split(":")[0] + ":v-test"
        container["readinessProbe"]["periodSeconds"] += 1
        self.assertEqual(len(review.compare(self.before, self.after)), 3)

    def test_resources(self):
        self.pod["containers"][0]["resources"] = {
            "requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"cpu": 1, "memory": "1Gi"}}
        self.assertEqual(len(review.compare(self.before, self.after)), 4)
        # Changing a value that is already set, then removing it.
        lower = copy.deepcopy(self.after)
        self.pod["containers"][0]["resources"]["requests"]["cpu"] = "100m"
        self.assertEqual(len(review.compare(lower, self.after)), 1)
        del self.pod["containers"][0]["resources"]["requests"]["cpu"]
        with self.assertRaises(ValueError):
            review.compare(lower, self.after)

    def test_other_resources(self):
        for resources in ({"limits": {"nvidia.com/gpu": 1}}, {"claims": [{"name": "device"}]},
                          {"requests": {"cpu": "0"}}, {"requests": {"cpu": True}},
                          {"limits": {"memory": "64"}}, {"limits": {"memory": "-1Gi"}}):
            with self.subTest(resources=resources), self.assertRaises(ValueError):
                self.pod["containers"][0]["resources"] = resources
                review.compare(self.before, self.after)

    def test_prune(self):
        self.after.popitem()
        with self.assertRaisesRegex(ValueError, "pruning"):
            review.compare(self.before, self.after)

    def test_zero_replicas(self):
        self.spec["replicas"] = 0
        with self.assertRaises(ValueError):
            review.compare(self.before, self.after)

    def test_privilege_changes(self):
        for field, value in [("hostNetwork", True), ("serviceAccountName", "other"),
                             ("volumes", [{"secret": {"secretName": "private"}}])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.pod[field] = value
                try:
                    review.compare(self.before, self.after)
                finally:
                    del self.pod[field]

    def test_privileged_container(self):
        self.pod["containers"][0]["securityContext"] = {"privileged": True}
        with self.assertRaises(ValueError):
            review.compare(self.before, self.after)

    def test_other_registry(self):
        self.pod["containers"][0]["image"] = "example.invalid/other:2"
        with self.assertRaises(ValueError):
            review.compare(self.before, self.after)
