using UnrealBuildTool;

public class TheOtherSideAI : ModuleRules
{
    public TheOtherSideAI(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new string[]
        {
            "Core",
            "CoreUObject",
            "Engine",
            "Projects",
            "Sockets",
            "Networking",
            "Json",
            "JsonUtilities",
            "AssetRegistry",
            "BlueprintGraph",
            "KismetCompiler",
            "UnrealEd",
            "AssetTools"
        });
    }
}
