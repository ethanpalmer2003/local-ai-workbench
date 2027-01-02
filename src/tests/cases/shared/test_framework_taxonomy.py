"""The framework taxonomy defines purposes, defaults per OS and the default/active/inactive order."""

import unittest

from src.config.models import catalog as model_cfg
from src.config.shared import framework_taxonomy as taxonomy
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.download.frameworks import framework_catalog
from src.shared.platform.selection import TARGET


class FrameworkTaxonomyTests(unittest.TestCase):
    def test_purposes_are_the_model_categories(self):
        self.assertEqual(tuple(model_cfg.CATEGORIES), taxonomy.PURPOSES)

    def test_every_default_serves_its_purpose_on_both_targets(self):
        for purpose in taxonomy.PURPOSES:
            for target in taxonomy.TARGETS:
                framework_id = taxonomy.default_framework(purpose, target)
                if framework_id is not None:
                    self.assertIn(purpose, taxonomy.purposes_of(framework_id))

    def test_shared_defaults_apply_everywhere_except_linux_video(self):
        self.assertIsNone(taxonomy.default_framework("videogen", "linux"))
        self.assertEqual(taxonomy.default_framework("videogen", "windows"), "comfyui")
        for purpose in taxonomy.PURPOSES:
            if purpose != "videogen":
                self.assertEqual(
                    taxonomy.default_framework(purpose, "windows"), taxonomy.default_framework(purpose, "linux")
                )

    def test_current_defaults_are_active_or_listed_as_known_inactive(self):
        known = taxonomy.KNOWN_INACTIVE_DEFAULTS.get(TARGET, {})
        active = framework_catalog.active_service_ids()
        for purpose, framework_id in DEFAULT_FRAMEWORKS.items():
            if framework_id is None:
                self.assertIsNone(taxonomy.default_framework(purpose, TARGET))
            elif framework_id in active:
                self.assertEqual(framework_catalog.framework_state(framework_id, purpose, TARGET), "default")
            else:
                self.assertIn(framework_id, known)
                self.assertTrue(known[framework_id])

    def test_every_catalog_tool_has_one_component_owner(self):
        from src.download.frameworks import framework_catalog

        def matches(tool_name: str, prefixes: tuple[str, ...]) -> bool:
            return any(tool_name == prefix or tool_name.startswith(prefix) for prefix in prefixes)

        for tool in framework_catalog.TOOLS:
            owners = [
                ("frameworks", leaf, entry.id)
                for leaf, entries in taxonomy.ENGINE_GROUPS
                for entry in entries
                if matches(tool.name, entry.tools)
            ]
            owners += [
                ("tools", leaf, entry.id)
                for leaf, _title, entries in taxonomy.TOOL_LEAVES
                for entry in entries
                if matches(tool.name, entry.tools)
            ]
            owners += [
                ("harnesses", "harnesses", harness)
                for harness, prefix in taxonomy.HARNESSES.items()
                if matches(tool.name, (prefix,))
            ]
            self.assertEqual(len(owners), 1, tool.name)
            self.assertEqual(taxonomy.component_owner(tool.name), owners[0])

    def test_purpose_tree_groups_leaves_under_parents(self):
        self.assertEqual(taxonomy.PURPOSES, tuple(leaf for _p, _t, leaves in taxonomy.PURPOSE_TREE for leaf in leaves))
        self.assertEqual(taxonomy.group_leaves("llm"), taxonomy.LLM_PURPOSES)
        self.assertEqual(taxonomy.group_leaves("asr"), ("asr",))
        self.assertEqual(taxonomy.group_leaves("harnesses"), ("harnesses",))
        self.assertEqual({parent for parent, _title, _leaves in taxonomy.PURPOSE_TREE}, {"llm", "speech", "media"})
        self.assertEqual(
            {parent: title for parent, title, _leaves in taxonomy.PURPOSE_TREE},
            {family: taxonomy.FAMILY_TITLES[family] for family, _entries in taxonomy.ENGINE_GROUPS},
        )
        self.assertEqual(len(set(taxonomy.FAMILY_TITLES.values())), len(taxonomy.FAMILY_TITLES))
        for _parent, parent_title, leaves in taxonomy.PURPOSE_TREE:
            for leaf in leaves:
                self.assertNotEqual(taxonomy.PURPOSE_TITLES[leaf].casefold(), parent_title.casefold())

    def test_every_catalog_tool_maps_to_purpose_groups(self):
        from src.download.frameworks import framework_catalog

        valid = {group for group, _title in taxonomy.GROUPS}
        for tool in framework_catalog.TOOLS:
            groups = taxonomy.tool_groups(tool.name)
            self.assertTrue(groups)
            self.assertTrue(set(groups) <= valid)
        self.assertEqual(taxonomy.tool_groups("speech/both/audiocpp/vulkan"), ("asr", "tts", "tts-multilingual"))
        self.assertEqual(taxonomy.tool_groups("llamacpp/vulkan"), taxonomy.purposes_of("llamacpp"))
        self.assertEqual(taxonomy.tool_groups("coding_agent/pi"), ("harnesses",))
        self.assertEqual(taxonomy.tool_groups("koboldcpp"), ("tools",))
        self.assertEqual(taxonomy.tool_groups("tools/open-webui"), ("tools",))

    def test_chat_interfaces_are_tools_not_llm_engines(self):
        framework_ids = {framework.id for framework in taxonomy.FRAMEWORKS}
        self.assertNotIn("koboldcpp", framework_ids)
        self.assertNotIn("openwebui", framework_ids)
        self.assertEqual(taxonomy.component_owner("koboldcpp"), ("tools", "chat-interfaces", "koboldcpp"))
        self.assertEqual(taxonomy.component_owner("tools/open-webui"), ("tools", "chat-interfaces", "openwebui"))
        self.assertEqual(set(taxonomy.service_tools()) & {"koboldcpp", "openwebui"}, {"koboldcpp", "openwebui"})
        self.assertEqual(taxonomy.TOOL_LEAF_TITLES["chat-interfaces"], "Interfaces: Chat")

    def test_llm_engine_active_state_follows_its_inference_record(self):
        loom = next(tool for tool in framework_catalog.TOOLS if tool.name == "loom/sdk")
        self.assertFalse(framework_catalog.tool_in_use(loom, "windows"))
        self.assertFalse(framework_catalog.tool_in_use(loom, "linux"))
        reason = framework_catalog.tool_deferred_reason(loom, "windows")
        self.assertIn("No Loom Qwen4", reason)
        self.assertNotIn("loom", framework_catalog.active_service_ids("windows"))

    def test_active_without_default_ranks_between_default_and_inactive(self):
        active = framework_catalog.active_service_ids()
        self.assertEqual(framework_catalog.framework_state("strata", "llm-coding", TARGET), "inactive")
        self.assertEqual(framework_catalog.framework_state("rustingstrata", "llm-coding", TARGET), "inactive")
        if "llamacpp" in active and DEFAULT_FRAMEWORKS["llm-coding"] != "llamacpp":
            self.assertEqual(framework_catalog.framework_state("llamacpp", "llm-coding", TARGET), "active")


if __name__ == "__main__":
    unittest.main()
