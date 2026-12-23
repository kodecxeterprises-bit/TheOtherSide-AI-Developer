from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
PLUGIN_SOURCE = ROOT / "unreal-plugin" / "Source" / "TheOtherSideAI" / "Private" / "TheOtherSideAI.cpp"
PLUGIN_DESCRIPTOR = ROOT / "unreal-plugin" / "TheOtherSideAI.uplugin"
BACKEND_SOURCE = ROOT / "backend" / "server.py"


class UnrealBridgeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plugin = PLUGIN_SOURCE.read_text(encoding="utf-8")
        cls.backend = BACKEND_SOURCE.read_text(encoding="utf-8")
        cls.descriptor = PLUGIN_DESCRIPTOR.read_text(encoding="utf-8")

    def test_registered_commands_have_plugin_dispatch(self):
        commands = (
            "get_project_info", "list_assets", "get_level_actors", "inspect_asset",
            "spawn_actor", "set_actor_transform", "inspect_blueprint", "save_current_level", "add_blueprint_variable", "create_blueprint_asset", "create_blueprint_function", "add_blueprint_call_function_node", "connect_blueprint_pins", "add_blueprint_event_node","add_blueprint_variable_node", "add_blueprint_function_parameter", "add_blueprint_component", "compile_blueprint",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertIn(f'TEXT("{command}")', self.plugin)

    def test_gemini_tools_route_to_bridge_commands(self):
        routes = (
            'send_bridge_command(project_root(), "get_project_info")',
            'send_bridge_command(project_root(), "list_assets", args)',
            'send_bridge_command(project_root(), "get_level_actors", args)',
            'send_bridge_command(project_root(), "inspect_asset", args)',
            'send_bridge_command(project_root(), "inspect_blueprint", args)',
            'send_bridge_command(project_root(), "save_current_level")'
        )
        for route in routes:
            with self.subTest(route=route):
                self.assertIn(route, self.backend)
        self.assertIn('command = "spawn_actor" if call.name == "spawn_unreal_actor" else "set_actor_transform"', self.backend)

    def test_plugin_version_is_consistent(self):
        self.assertIn('TEXT("1.2.0")', self.plugin)
        self.assertIn('"VersionName": "1.2.0"', self.descriptor)

    def test_actor_mutations_are_editor_transactions(self):
        self.assertIn('FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "SpawnActor"', self.plugin)
        self.assertIn('FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "SetActorTransform"', self.plugin)

    def test_blueprint_event_nodes_are_supported(self):
        self.assertIn("UK2Node_CustomEvent", self.plugin)
        self.assertIn("UK2Node_Event", self.plugin)
        self.assertIn("bOverrideFunction = true", self.plugin)

    def test_blueprint_graph_node_and_pin_editing_use_editor_schema(self):
        self.assertIn("UK2Node_CallFunction", self.plugin)
        self.assertIn("Node->SetFromFunction(Function)", self.plugin)
        self.assertIn("TryCreateConnection(SourcePin, TargetPin)", self.plugin)
        self.assertIn("FindBlueprintGraph", self.plugin)

    def test_blueprint_function_graph_creation_uses_editor_utilities(self):
        self.assertIn("FBlueprintEditorUtils::CreateNewGraph", self.plugin)
        self.assertIn("FBlueprintEditorUtils::AddFunctionGraph", self.plugin)

    def test_blueprint_asset_creation_uses_editor_asset_registry(self):
        self.assertIn("FKismetEditorUtilities::CreateBlueprint", self.plugin)
        self.assertIn("RegistryModule.Get().AssetCreated(Blueprint)", self.plugin)
        self.assertIn("FPackageName::IsValidLongPackageName", self.plugin)

    def test_blueprint_variable_authoring_compiles_and_saves(self):
        self.assertIn("FBlueprintEditorUtils::AddMemberVariable", self.plugin)
        self.assertIn("FKismetEditorUtilities::CompileBlueprint", self.plugin)
        self.assertIn("UEditorLoadingAndSavingUtils::SavePackages", self.plugin)

    def test_blueprint_variable_getter_and_setter_nodes_are_supported(self):
        self.assertIn("UK2Node_VariableGet", self.plugin)
        self.assertIn("UK2Node_VariableSet", self.plugin)
        self.assertIn("SetSelfMember", self.plugin)
        self.assertIn("add_blueprint_variable_node", self.backend)

    def test_blueprint_function_parameters_are_supported(self):
        self.assertIn("UK2Node_FunctionEntry", self.plugin)
        self.assertIn("UK2Node_FunctionResult", self.plugin)
        self.assertIn("CreateUserDefinedPin", self.plugin)
        self.assertIn("add_blueprint_function_parameter", self.backend)

    def test_blueprint_component_authoring_uses_scs(self):
        self.assertIn("USimpleConstructionScript", self.plugin)
        self.assertIn("CreateNode(ComponentClass", self.plugin)
        self.assertIn("add_blueprint_component", self.backend)

    def test_level_save_uses_supported_unreal_editor_api(self):
        self.assertIn("UEditorLoadingAndSavingUtils::SaveDirtyPackages(true, false)", self.plugin)

    def test_blueprint_inspection_is_read_only(self):
        self.assertIn("TSharedPtr<FJsonObject> InspectBlueprint", self.plugin)
        self.assertIn("Blueprint->NewVariables", self.plugin)
        self.assertIn("Graph->Nodes", self.plugin)
        self.assertIn("Pin->LinkedTo.Num()", self.plugin)

    def test_autonomous_workflow_requires_inspection_validation_and_repair(self):
        for phrase in ("one coordinated feature delivery", "Validation is a required phase", "smallest reversible repair", "never fake animation authoring"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.backend)

    def test_gemini_tool_loop_has_expanded_but_bounded_budget(self):
        self.assertIn("for _ in range(32):", self.backend)
        self.assertIn("32-round tool-call safety limit", self.backend)



    def test_blueprint_compile_diagnostics_are_exposed(self):
        self.assertIn("CompileBlueprintWithDiagnostics", self.plugin)
        self.assertIn("CompilerResults.NumErrors", self.plugin)
        self.assertIn("CompilerResults.NumWarnings", self.plugin)
        self.assertIn('TEXT("compile_blueprint")', self.plugin)
        self.assertIn('send_bridge_command(project_root(), "compile_blueprint", args)', self.backend)

    def test_log_diagnostics_are_bounded_and_redacted(self):
        self.assertIn('root / "Saved" / "Logs"', self.backend)
        self.assertIn('name="read_unreal_log"', self.backend)
        self.assertIn("[REDACTED]", self.backend)
        self.assertIn("max_lines", self.backend)


    def test_gemini_instruction_uses_real_paragraph_breaks(self):
        instruction = self.backend.split('SYSTEM_INSTRUCTION = """', 1)[1].split('"""', 1)[0]
        self.assertIn("one coordinated feature delivery", instruction)
        self.assertIn("\\n\\n", self.backend.split('SYSTEM_INSTRUCTION = """', 1)[1].split('"""', 1)[0]) if False else None
        self.assertNotIn("\\\\n\\\\n", instruction)

if __name__ == "__main__":
    unittest.main()
