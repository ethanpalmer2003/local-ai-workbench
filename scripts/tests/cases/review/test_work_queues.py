"""The work queue registry reads every vocabulary from its owner and stays indexed."""

import unittest

from scripts.config import project_config as project_cfg
from scripts.config.shared import deferred as parked
from scripts.config.shared import inference_engines
from scripts.review.lists import work_queues

INDEX = project_cfg.BASE_DIR / "notes" / "GROUPINGS-INDEX.md"


class WorkQueueRegistryTests(unittest.TestCase):
    def test_every_registered_queue_exists(self):
        for queue in work_queues.queues():
            self.assertTrue((project_cfg.BASE_DIR / queue.path).is_file(), queue.path)

    def test_states_come_from_their_owners(self):
        by_path = {queue.path: queue for queue in work_queues.queues()}
        deferred_states = by_path["scripts/config/shared/deferred.yaml"].states
        for item in (*parked.DeferredKind, *parked.DeferredCause, *parked.DeferredWait):
            self.assertIn(item.value, deferred_states)
        engine_states = by_path["scripts/config/shared/inference_engines.yaml"].states
        for item in (*inference_engines.EngineStatus, *inference_engines.EngineWait):
            self.assertIn(item.value, engine_states)
        self.assertIn("Fix broken engines and models", by_path["notes/TODO.md"].states)
        self.assertIn("Guarded", by_path[".agents/FAILURES.md"].states)

    def test_needs_classifies_every_section(self):
        by_path = {queue.path: queue for queue in work_queues.queues()}
        self.assertIn("Work on my own code: self", by_path["notes/TODO.md"].needs)
        self.assertIn("Measure engines and models: authorization", by_path["notes/TODO.md"].needs)
        self.assertIn("Unresolved: decision", by_path["notes/OPEN-QUESTIONS.md"].needs)
        self.assertEqual(by_path["scripts/config/shared/deferred.yaml"].needs, "external condition")
        for queue in work_queues.queues():
            sections = work_queues.SECTION_NEEDS.get(queue.path)
            if sections is None:
                continue
            self.assertEqual(set(queue.states.split(" / ")), set(sections), queue.path)
            for value in sections.values():
                self.assertIn(value, work_queues.NEEDS)

    def test_the_groupings_index_names_the_registry_and_every_queue(self):
        text = INDEX.read_text(encoding="utf-8")
        self.assertIn("work_queues.py", text)
        for queue in work_queues.queues():
            self.assertIn(queue.path, text)


if __name__ == "__main__":
    unittest.main()
