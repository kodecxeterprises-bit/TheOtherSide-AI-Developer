#include "Modules/ModuleManager.h"
#include "HAL/Runnable.h"
#include "HAL/RunnableThread.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformFileManager.h"
#include "HAL/FileManager.h"
#include "Misc/Paths.h"
#include "Misc/FileHelper.h"
#include "Misc/App.h"
#include "Misc/EngineVersion.h"
#include "Misc/PackageName.h"
#include "Sockets.h"
#include "SocketSubsystem.h"
#include "IPAddress.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Dom/JsonObject.h"
#include "Async/Async.h"
#include "Editor.h"
#include "Engine/World.h"
#include "Engine/Level.h"
#include "Engine/Blueprint.h"
#include "UObject/UnrealType.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphNode.h"
#include "EdGraph/EdGraphSchema.h"
#include "EdGraphSchema_K2.h"
#include "K2Node_CallFunction.h"
#include "K2Node_Event.h"
#include "K2Node_CustomEvent.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "K2Node_FunctionEntry.h"
#include "K2Node_FunctionResult.h"
#include "K2Node_EditablePinBase.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/SCS_Node.h"
#include "Components/ActorComponent.h"
#include "Kismet2/CompilerResultsLog.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "EdGraph/EdGraphPin.h"
#include "GameFramework/Actor.h"
#include "ScopedTransaction.h"
#include "FileHelpers.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetRegistry/IAssetRegistry.h"
#include "AssetRegistry/AssetData.h"
#include "AssetToolsModule.h"
#include "IAssetTools.h"
#include "AssetImportTask.h"
#include "Factories/FbxImportUI.h"
#include "Engine/SkeletalMesh.h"

DEFINE_LOG_CATEGORY_STATIC(LogTheOtherSideAI, Log, All);

namespace
{
    constexpr uint32 BridgePort = 47831;
    constexpr int32 MaxRequestBytes = 8192;
    constexpr int32 MaxAssetResults = 100;

    TSharedPtr<FJsonObject> MakeError(const FString& Error)
    {
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), false);
        Result->SetStringField(TEXT("error"), Error);
        return Result;
    }

    TSharedPtr<FJsonObject> GetProjectInfo()
    {
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("project_name"), FApp::GetProjectName());
        Result->SetStringField(TEXT("project_file"), FPaths::GetProjectFilePath());
        Result->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());

        UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        Result->SetStringField(TEXT("current_map"), World ? World->GetMapName() : FString());
        Result->SetNumberField(TEXT("actor_count"), World && World->GetCurrentLevel() ? World->GetCurrentLevel()->Actors.Num() : 0);
        Result->SetBoolField(TEXT("editor_world_available"), World != nullptr);
        return Result;
    }

    TSharedPtr<FJsonObject> ListAssets(const TSharedPtr<FJsonObject>& Payload)
    {
        FString Path = TEXT("/Game");
        if (Payload.IsValid())
        {
            FString RequestedPath;
            if (Payload->TryGetStringField(TEXT("path"), RequestedPath) && !RequestedPath.IsEmpty())
                Path = RequestedPath;
        }
        if (!Path.StartsWith(TEXT("/Game")) && !Path.StartsWith(TEXT("/Engine")))
            return MakeError(TEXT("Asset path must begin with /Game or /Engine."));

        int32 Limit = MaxAssetResults;
        if (Payload.IsValid())
        {
            double RequestedLimit = 0;
            if (Payload->TryGetNumberField(TEXT("limit"), RequestedLimit))
                Limit = FMath::Clamp(static_cast<int32>(RequestedLimit), 1, MaxAssetResults);
        }

        FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
        TArray<FAssetData> Assets;
        AssetRegistryModule.Get().GetAssetsByPath(FName(*Path), Assets, true);

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        TArray<TSharedPtr<FJsonValue>> Items;
        const int32 Count = FMath::Min(Assets.Num(), Limit);
        for (int32 Index = 0; Index < Count; ++Index)
        {
            const FAssetData& Asset = Assets[Index];
            TSharedPtr<FJsonObject> Item = MakeShared<FJsonObject>();
            Item->SetStringField(TEXT("name"), Asset.AssetName.ToString());
            Item->SetStringField(TEXT("class"), Asset.AssetClassPath.ToString());
            Item->SetStringField(TEXT("package"), Asset.PackageName.ToString());
            Item->SetStringField(TEXT("path"), Asset.PackagePath.ToString());
            Item->SetStringField(TEXT("object_path"), Asset.GetSoftObjectPath().ToString());
            Items.Add(MakeShared<FJsonValueObject>(Item));
        }
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("query_path"), Path);
        Result->SetNumberField(TEXT("count"), Items.Num());
        Result->SetNumberField(TEXT("total_found"), Assets.Num());
        Result->SetBoolField(TEXT("truncated"), Assets.Num() > Items.Num());
        Result->SetArrayField(TEXT("assets"), Items);
        return Result;
    }

    TSharedPtr<FJsonObject> GetLevelActors(const TSharedPtr<FJsonObject>& Payload)
    {
        int32 Limit = 100;
        if (Payload.IsValid())
        {
            double RequestedLimit = 0;
            if (Payload->TryGetNumberField(TEXT("limit"), RequestedLimit))
                Limit = FMath::Clamp(static_cast<int32>(RequestedLimit), 1, 200);
        }

        UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        if (!World || !World->GetCurrentLevel())
            return MakeError(TEXT("No editor level is currently available."));

        TArray<TSharedPtr<FJsonValue>> Items;
        int32 Total = 0;
        for (AActor* Actor : World->GetCurrentLevel()->Actors)
        {
            if (!IsValid(Actor)) continue;
            ++Total;
            if (Items.Num() >= Limit) continue;

            TSharedPtr<FJsonObject> Item = MakeShared<FJsonObject>();
            Item->SetStringField(TEXT("name"), Actor->GetName());
            Item->SetStringField(TEXT("label"), Actor->GetActorLabel());
            Item->SetStringField(TEXT("class"), Actor->GetClass()->GetPathName());
            Item->SetStringField(TEXT("object_path"), Actor->GetPathName());
            Item->SetBoolField(TEXT("is_editor_only"), Actor->IsEditorOnly());
            const FVector Location = Actor->GetActorLocation();
            const FVector Rotation = Actor->GetActorRotation().Euler();
            const FVector Scale = Actor->GetActorScale3D();
            TSharedPtr<FJsonObject> LocationJson = MakeShared<FJsonObject>();
            LocationJson->SetNumberField(TEXT("x"), Location.X);
            LocationJson->SetNumberField(TEXT("y"), Location.Y);
            LocationJson->SetNumberField(TEXT("z"), Location.Z);
            TSharedPtr<FJsonObject> RotationJson = MakeShared<FJsonObject>();
            RotationJson->SetNumberField(TEXT("x"), Rotation.X);
            RotationJson->SetNumberField(TEXT("y"), Rotation.Y);
            RotationJson->SetNumberField(TEXT("z"), Rotation.Z);
            TSharedPtr<FJsonObject> ScaleJson = MakeShared<FJsonObject>();
            ScaleJson->SetNumberField(TEXT("x"), Scale.X);
            ScaleJson->SetNumberField(TEXT("y"), Scale.Y);
            ScaleJson->SetNumberField(TEXT("z"), Scale.Z);
            Item->SetObjectField(TEXT("location"), LocationJson);
            Item->SetObjectField(TEXT("rotation"), RotationJson);
            Item->SetObjectField(TEXT("scale"), ScaleJson);
            Items.Add(MakeShared<FJsonValueObject>(Item));
        }

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("level"), World->GetMapName());
        Result->SetNumberField(TEXT("count"), Items.Num());
        Result->SetNumberField(TEXT("total_found"), Total);
        Result->SetBoolField(TEXT("truncated"), Total > Items.Num());
        Result->SetArrayField(TEXT("actors"), Items);
        return Result;
    }

    TSharedPtr<FJsonObject> InspectAsset(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) || ObjectPath.IsEmpty())
            return MakeError(TEXT("object_path is required."));

        if (!ObjectPath.StartsWith(TEXT("/Game/")) && !ObjectPath.StartsWith(TEXT("/Engine/")))
            return MakeError(TEXT("Asset object path must begin with /Game/ or /Engine/."));

        FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
        TArray<FAssetData> Assets;
        AssetRegistryModule.Get().GetAssetsByPath(FName(*FPackageName::GetLongPackagePath(ObjectPath)), Assets, true);

        for (const FAssetData& Asset : Assets)
        {
            if (Asset.GetSoftObjectPath().ToString() != ObjectPath) continue;

            TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
            Result->SetBoolField(TEXT("ok"), true);
            Result->SetStringField(TEXT("name"), Asset.AssetName.ToString());
            Result->SetStringField(TEXT("class"), Asset.AssetClassPath.ToString());
            Result->SetStringField(TEXT("package"), Asset.PackageName.ToString());
            Result->SetStringField(TEXT("object_path"), Asset.GetSoftObjectPath().ToString());
            return Result;
        }
        return MakeError(TEXT("Asset was not found in the Asset Registry."));
    }







    TSharedPtr<FJsonObject> ImportSkeletalAsset(const TSharedPtr<FJsonObject>& Payload)
    {
        FString SourcePath, DestinationPath, AssetName;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("source_path"), SourcePath) ||
            !Payload->TryGetStringField(TEXT("destination_path"), DestinationPath))
            return MakeError(TEXT("source_path and destination_path are required."));
        Payload->TryGetStringField(TEXT("asset_name"), AssetName);
        SourcePath = FPaths::ConvertRelativePathToFull(SourcePath);
        if (!FPaths::FileExists(SourcePath))
            return MakeError(TEXT("The source FBX file does not exist on the Unreal machine."));
        if (!SourcePath.EndsWith(TEXT(".fbx"), ESearchCase::IgnoreCase))
            return MakeError(TEXT("Only FBX skeletal mesh imports are supported."));
        if (!DestinationPath.StartsWith(TEXT("/Game/")) || DestinationPath.Contains(TEXT("..")))
            return MakeError(TEXT("destination_path must be a safe project content path beginning with /Game/."));
        if (AssetName.IsEmpty()) AssetName = FPaths::GetBaseFilename(SourcePath);
        if (AssetName.Contains(TEXT("/")) || AssetName.Contains(TEXT("\\\\")) || AssetName.Contains(TEXT("..")))
            return MakeError(TEXT("asset_name must be a simple asset name."));
        const FString PackageName = DestinationPath / AssetName;
        if (FPackageName::DoesPackageExist(PackageName))
            return MakeError(TEXT("An asset with this name already exists. Choose a new name; existing assets are never replaced."));

        FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
        UAssetImportTask* Task = NewObject<UAssetImportTask>();
        if (!Task) return MakeError(TEXT("Could not allocate an Unreal asset import task."));
        Task->Filename = SourcePath;
        Task->DestinationPath = DestinationPath;
        Task->DestinationName = AssetName;
        Task->bAutomated = true;
        Task->bReplaceExisting = false;
        Task->bSave = true;

        UFbxImportUI* Options = NewObject<UFbxImportUI>();
        Options->bImportMesh = true;
        Options->bImportAsSkeletal = true;
        Options->bImportMaterials = false;
        Options->bImportTextures = false;
        Options->bCreatePhysicsAsset = true;
        Task->Options = Options;

        TArray<UAssetImportTask*> Tasks;
        Tasks.Add(Task);
        AssetToolsModule.Get().ImportAssetTasks(Tasks);

        const TArray<FString> ImportedPaths = Task->GetImportedObjectPaths();
        FString SkeletalMeshPath;
        for (const FString& ImportedPath : ImportedPaths)
        {
            UObject* ImportedObject = LoadObject<UObject>(nullptr, *ImportedPath);
            if (ImportedObject && ImportedObject->IsA<USkeletalMesh>())
            {
                SkeletalMeshPath = ImportedPath;
                break;
            }
        }
        if (SkeletalMeshPath.IsEmpty())
            return MakeError(TEXT("Import produced no SkeletalMesh. Inspect the Unreal Output Log for FBX importer errors."));

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("skeletal_mesh"), SkeletalMeshPath);
        Result->SetStringField(TEXT("destination_path"), DestinationPath);
        Result->SetStringField(TEXT("asset_name"), AssetName);
        Result->SetBoolField(TEXT("replace_existing"), false);
        TArray<TSharedPtr<FJsonValue>> ImportedValues;
        for (const FString& ImportedPath : ImportedPaths)
            ImportedValues.Add(MakeShared<FJsonValueString>(ImportedPath));
        Result->SetArrayField(TEXT("imported_assets"), ImportedValues);
        Result->SetStringField(TEXT("message"), TEXT("FBX imported through Unreal AssetTools without replacing existing assets."));
        return Result;
    }

    UEdGraph* FindBlueprintGraph(UBlueprint* Blueprint, const FString& GraphName)
    {
        if (!Blueprint) return nullptr;
        auto FindIn = [&GraphName](const auto& GraphArray) -> UEdGraph*
        {
            for (const auto& GraphReference : GraphArray)
            {
                UEdGraph* Graph = GraphReference;
                if (IsValid(Graph) && (Graph->GetName() == GraphName || Graph->GetPathName() == GraphName))
                    return Graph;
            }
            return nullptr;
        };
        if (UEdGraph* Graph = FindIn(Blueprint->UbergraphPages)) return Graph;
        if (UEdGraph* Graph = FindIn(Blueprint->FunctionGraphs)) return Graph;
        return FindIn(Blueprint->MacroGraphs);
    }

    TSharedPtr<FJsonObject> CompileBlueprintWithDiagnostics(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) || ObjectPath.IsEmpty())
            return MakeError(TEXT("object_path is required."));
        if (!ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("Only project Blueprints under /Game can be compiled by this command."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint)
            return MakeError(TEXT("The requested project Blueprint could not be loaded."));
        FCompilerResultsLog CompilerResults;
        FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::None, &CompilerResults);
        const bool bCompiled = Blueprint->Status != BS_Error && CompilerResults.NumErrors == 0;
        bool bSaved = false;
        if (bCompiled)
        {
            TArray<UPackage*> PackagesToSave;
            PackagesToSave.Add(Blueprint->GetOutermost());
            bSaved = UEditorLoadingAndSavingUtils::SavePackages(PackagesToSave, true);
        }
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), bCompiled && bSaved);
        Result->SetBoolField(TEXT("compiled"), bCompiled);
        Result->SetBoolField(TEXT("saved"), bSaved);
        Result->SetStringField(TEXT("object_path"), ObjectPath);
        Result->SetStringField(TEXT("status"), Blueprint->Status == BS_Error ? TEXT("error") : (Blueprint->Status == BS_UpToDate ? TEXT("up_to_date") : TEXT("unknown_or_needs_attention")));
        Result->SetNumberField(TEXT("error_count"), CompilerResults.NumErrors);
        Result->SetNumberField(TEXT("warning_count"), CompilerResults.NumWarnings);
        Result->SetStringField(TEXT("message"), bCompiled ? (bSaved ? TEXT("Blueprint compiled without compiler errors and was saved.") : TEXT("Blueprint compiled without errors, but saving failed.")) : TEXT("Blueprint compilation reported errors. Read the latest Unreal log before attempting a targeted repair."));
        return Result;
    }

    bool CompileAndSaveBlueprint(UBlueprint* Blueprint)
    {
        if (!Blueprint) return false;
        FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
        FKismetEditorUtilities::CompileBlueprint(Blueprint);
        if (Blueprint->Status == BS_Error) return false;
        TArray<UPackage*> PackagesToSave;
        PackagesToSave.Add(Blueprint->GetOutermost());
        return UEditorLoadingAndSavingUtils::SavePackages(PackagesToSave, true);
    }

    TSharedPtr<FJsonObject> AddBlueprintCallFunctionNode(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, GraphName, FunctionClassPath, FunctionName;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("graph_name"), GraphName) ||
            !Payload->TryGetStringField(TEXT("function_class_path"), FunctionClassPath) ||
            !Payload->TryGetStringField(TEXT("function_name"), FunctionName))
            return MakeError(TEXT("object_path, graph_name, function_class_path, and function_name are required."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint || !ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("The requested project Blueprint could not be loaded."));
        UEdGraph* Graph = FindBlueprintGraph(Blueprint, GraphName);
        if (!Graph || !Graph->GetSchema() || !Graph->GetSchema()->IsA<UEdGraphSchema_K2>())
            return MakeError(TEXT("The requested K2 graph was not found in the Blueprint."));
        UClass* FunctionClass = LoadObject<UClass>(nullptr, *FunctionClassPath);
        UFunction* Function = FunctionClass ? FunctionClass->FindFunctionByName(FName(*FunctionName)) : nullptr;
        if (!Function || !Function->HasAnyFunctionFlags(FUNC_BlueprintCallable | FUNC_BlueprintPure | FUNC_BlueprintEvent))
            return MakeError(TEXT("The requested function is missing or is not exposed to Blueprint."));

        double X = 0, Y = 0;
        Payload->TryGetNumberField(TEXT("x"), X);
        Payload->TryGetNumberField(TEXT("y"), Y);
        if (!FMath::IsFinite(X) || !FMath::IsFinite(Y) || FMath::Abs(X) > 1000000 || FMath::Abs(Y) > 1000000)
            return MakeError(TEXT("Node coordinates must be finite and within the supported range."));

        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintCallNode", "TheOtherSideAI: Add Blueprint Call Node"));
        Blueprint->Modify();
        Graph->Modify();
        UK2Node_CallFunction* Node = NewObject<UK2Node_CallFunction>(Graph);
        if (!Node) return MakeError(TEXT("Unreal could not allocate the Blueprint call node."));
        Node->SetFromFunction(Function);
        Node->NodePosX = static_cast<int32>(X);
        Node->NodePosY = static_cast<int32>(Y);
        Graph->AddNode(Node, true, false);
        Node->CreateNewGuid();
        Node->PostPlacedNewNode();
        Node->AllocateDefaultPins();
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("The call node was added, but Blueprint compilation or saving failed. Inspect compiler results."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("node_guid"), Node->NodeGuid.ToString());
        Result->SetStringField(TEXT("node_title"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
        Result->SetStringField(TEXT("graph"), Graph->GetName());
        Result->SetStringField(TEXT("message"), TEXT("Blueprint call-function node added, compiled, and saved. Pins can now be connected by node GUID and pin name."));
        return Result;
    }


    TSharedPtr<FJsonObject> AddBlueprintEventNode(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, GraphName, EventName, OwnerClassPath;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("graph_name"), GraphName) ||
            !Payload->TryGetStringField(TEXT("event_name"), EventName))
            return MakeError(TEXT("object_path, graph_name, and event_name are required."));
        Payload->TryGetStringField(TEXT("owner_class_path"), OwnerClassPath);
        if (EventName.IsEmpty() || EventName.Len() > 64 || EventName.Contains(TEXT(" ")) ||
            EventName.Contains(TEXT("/")) || EventName.Contains(TEXT(".")))
            return MakeError(TEXT("event_name must be a simple identifier."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint || !ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("The requested project Blueprint could not be loaded."));
        UEdGraph* Graph = FindBlueprintGraph(Blueprint, GraphName);
        if (!Graph || !Graph->GetSchema() || !Graph->GetSchema()->IsA<UEdGraphSchema_K2>())
            return MakeError(TEXT("The requested K2 graph was not found."));
        bool bIsEventGraph = false;
        for (const auto& EventGraphReference : Blueprint->UbergraphPages)
        {
            UEdGraph* EventGraph = EventGraphReference;
            if (EventGraph == Graph) { bIsEventGraph = true; break; }
        }
        if (!bIsEventGraph)
            return MakeError(TEXT("Event nodes can only be added to the Blueprint Event Graph."));
        UClass* OwnerClass = nullptr;
        if (!OwnerClassPath.IsEmpty())
        {
            OwnerClass = LoadObject<UClass>(nullptr, *OwnerClassPath);
            if (!OwnerClass || !OwnerClass->FindFunctionByName(FName(*EventName)))
                return MakeError(TEXT("The requested event function does not exist on the supplied owner class."));
        }
        for (UEdGraphNode* ExistingNode : Graph->Nodes)
        {
            if (UK2Node_Event* ExistingEvent = Cast<UK2Node_Event>(ExistingNode))
                if (ExistingEvent->GetFunctionName() == FName(*EventName))
                    return MakeError(TEXT("An event with that name already exists in this graph."));
        }
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintEventNode", "TheOtherSideAI: Add Blueprint Event Node"));
        Blueprint->Modify();
        Graph->Modify();
        UK2Node_Event* EventNode = nullptr;
        if (OwnerClass)
        {
            EventNode = NewObject<UK2Node_Event>(Graph);
            EventNode->EventReference.SetExternalMember(FName(*EventName), OwnerClass);
            EventNode->bOverrideFunction = true;
        }
        else
        {
            UK2Node_CustomEvent* CustomEvent = NewObject<UK2Node_CustomEvent>(Graph);
            CustomEvent->CustomFunctionName = FName(*EventName);
            EventNode = CustomEvent;
        }
        if (!EventNode) return MakeError(TEXT("Unreal could not allocate the Blueprint event node."));
        EventNode->NodePosX = 0;
        EventNode->NodePosY = 0;
        double X = 0, Y = 0;
        Payload->TryGetNumberField(TEXT("x"), X);
        Payload->TryGetNumberField(TEXT("y"), Y);
        if (FMath::IsFinite(X) && FMath::IsFinite(Y) && FMath::Abs(X) <= 1000000 && FMath::Abs(Y) <= 1000000)
        {
            EventNode->NodePosX = static_cast<int32>(X);
            EventNode->NodePosY = static_cast<int32>(Y);
        }
        Graph->AddNode(EventNode, true, false);
        EventNode->CreateNewGuid();
        EventNode->PostPlacedNewNode();
        EventNode->AllocateDefaultPins();
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("The event node was added, but Blueprint compilation or saving failed."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("node_guid"), EventNode->NodeGuid.ToString());
        Result->SetStringField(TEXT("event_name"), EventName);
        Result->SetStringField(TEXT("graph"), Graph->GetName());
        Result->SetStringField(TEXT("kind"), OwnerClass ? TEXT("override") : TEXT("custom"));
        Result->SetStringField(TEXT("message"), TEXT("Blueprint event node added, compiled, and saved."));
        return Result;
    }

    TSharedPtr<FJsonObject> ConnectBlueprintPins(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, GraphName, SourceGuidString, SourcePinName, TargetGuidString, TargetPinName;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("graph_name"), GraphName) ||
            !Payload->TryGetStringField(TEXT("source_node_guid"), SourceGuidString) ||
            !Payload->TryGetStringField(TEXT("source_pin_name"), SourcePinName) ||
            !Payload->TryGetStringField(TEXT("target_node_guid"), TargetGuidString) ||
            !Payload->TryGetStringField(TEXT("target_pin_name"), TargetPinName))
            return MakeError(TEXT("Blueprint path, graph name, both node GUIDs, and both pin names are required."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint || !ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("The requested project Blueprint could not be loaded."));
        UEdGraph* Graph = FindBlueprintGraph(Blueprint, GraphName);
        if (!Graph || !Graph->GetSchema())
            return MakeError(TEXT("The requested graph was not found."));
        FGuid SourceGuid, TargetGuid;
        if (!FGuid::Parse(SourceGuidString, SourceGuid) || !FGuid::Parse(TargetGuidString, TargetGuid))
            return MakeError(TEXT("Node GUIDs must be valid GUID strings."));
        UEdGraphNode* SourceNode = nullptr;
        UEdGraphNode* TargetNode = nullptr;
        for (UEdGraphNode* Node : Graph->Nodes)
        {
            if (!IsValid(Node)) continue;
            if (Node->NodeGuid == SourceGuid) SourceNode = Node;
            if (Node->NodeGuid == TargetGuid) TargetNode = Node;
        }
        if (!SourceNode || !TargetNode)
            return MakeError(TEXT("One or both nodes were not found in the selected graph."));
        UEdGraphPin* SourcePin = SourceNode->FindPin(FName(*SourcePinName));
        UEdGraphPin* TargetPin = TargetNode->FindPin(FName(*TargetPinName));
        if (!SourcePin || !TargetPin)
            return MakeError(TEXT("One or both pins were not found. Inspect the Blueprint again for current pin names."));
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "ConnectBlueprintPins", "TheOtherSideAI: Connect Blueprint Pins"));
        Blueprint->Modify();
        Graph->Modify();
        if (!Graph->GetSchema()->TryCreateConnection(SourcePin, TargetPin))
            return MakeError(TEXT("The Unreal Blueprint graph schema rejected this pin connection."));
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("The pin connection was made, but Blueprint compilation or saving failed. Inspect compiler results."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("graph"), Graph->GetName());
        Result->SetStringField(TEXT("message"), TEXT("Blueprint pins connected, Blueprint compiled, and asset saved."));
        return Result;
    }

    TSharedPtr<FJsonObject> CreateBlueprintFunction(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, FunctionNameString;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("function_name"), FunctionNameString))
            return MakeError(TEXT("object_path and function_name are required."));
        if (!ObjectPath.StartsWith(TEXT("/Game/")) || FunctionNameString.IsEmpty() ||
            FunctionNameString.Len() > 64 || FunctionNameString.Contains(TEXT(" ")) ||
            FunctionNameString.Contains(TEXT("/")) || FunctionNameString.Contains(TEXT(".")))
            return MakeError(TEXT("Use a project Blueprint path and a simple function name without spaces, dots, or slashes."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint)
            return MakeError(TEXT("The requested asset could not be loaded as a UBlueprint."));
        const FName FunctionName(*FunctionNameString);
        for (UEdGraph* ExistingGraph : Blueprint->FunctionGraphs)
            if (IsValid(ExistingGraph) && ExistingGraph->GetFName() == FunctionName)
                return MakeError(TEXT("A function graph with that name already exists in the Blueprint."));

        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "CreateBlueprintFunction", "TheOtherSideAI: Create Blueprint Function"));
        Blueprint->Modify();
        UEdGraph* FunctionGraph = FBlueprintEditorUtils::CreateNewGraph(
            Blueprint, FunctionName, UEdGraph::StaticClass(), UEdGraphSchema_K2::StaticClass());
        if (!FunctionGraph)
            return MakeError(TEXT("Unreal could not create the requested function graph."));
        FBlueprintEditorUtils::AddFunctionGraph(Blueprint, FunctionGraph, true, static_cast<UClass*>(nullptr));
        FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
        FKismetEditorUtilities::CompileBlueprint(Blueprint);
        TArray<UPackage*> PackagesToSave;
        PackagesToSave.Add(Blueprint->GetOutermost());
        const bool bSaved = UEditorLoadingAndSavingUtils::SavePackages(PackagesToSave, true);

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), bSaved && Blueprint->Status != BS_Error);
        Result->SetStringField(TEXT("blueprint"), Blueprint->GetPathName());
        Result->SetStringField(TEXT("function_name"), FunctionName.ToString());
        Result->SetStringField(TEXT("compile_status"), Blueprint->Status == BS_Error ? TEXT("Error") : TEXT("Compiled"));
        Result->SetBoolField(TEXT("saved"), bSaved);
        Result->SetStringField(TEXT("message"), bSaved && Blueprint->Status != BS_Error
            ? TEXT("Function graph created, Blueprint compiled, and asset saved.")
            : TEXT("Function graph was created but compile or save did not complete successfully."));
        return Result;
    }

    TSharedPtr<FJsonObject> CreateBlueprintAsset(const TSharedPtr<FJsonObject>& Payload)
    {
        FString FolderPath, AssetNameString, ParentClassPath;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("folder_path"), FolderPath) ||
            !Payload->TryGetStringField(TEXT("asset_name"), AssetNameString) ||
            !Payload->TryGetStringField(TEXT("parent_class_path"), ParentClassPath))
            return MakeError(TEXT("folder_path, asset_name, and parent_class_path are required."));
        if (!FolderPath.StartsWith(TEXT("/Game/")) || FolderPath.Contains(TEXT("..")) ||
            AssetNameString.IsEmpty() || AssetNameString.Len() > 64 ||
            AssetNameString.Contains(TEXT("/")) || AssetNameString.Contains(TEXT(".")) || AssetNameString.Contains(TEXT(" ")))
            return MakeError(TEXT("Use a valid /Game/ folder path and a simple asset name without spaces, dots, or slashes."));
        const FString PackageName = FolderPath + TEXT("/") + AssetNameString;
        if (!FPackageName::IsValidLongPackageName(PackageName, false, static_cast<FPackageName::EErrorCode*>(nullptr)))
            return MakeError(TEXT("The requested Blueprint package path is invalid."));
        if (FPackageName::DoesPackageExist(PackageName, nullptr, false))
            return MakeError(TEXT("A package already exists at the requested Blueprint path."));
        const FString FolderOnDisk = FPaths::Combine(FPaths::ProjectContentDir(), FolderPath.Mid(6));
        if (!IFileManager::Get().MakeDirectory(*FolderOnDisk, true))
            return MakeError(TEXT("Unreal could not create the requested Content folder."));
        UClass* ParentClass = LoadObject<UClass>(nullptr, *ParentClassPath);
        if (!ParentClass || ParentClass->HasAnyClassFlags(CLASS_Abstract | CLASS_Deprecated | CLASS_NewerVersionExists))
            return MakeError(TEXT("The requested Blueprint parent class is missing, abstract, or deprecated."));
        UPackage* Package = CreatePackage(*PackageName);
        if (!Package)
            return MakeError(TEXT("Unreal could not create the requested Blueprint package."));
        if (FindObject<UObject>(Package, *AssetNameString))
            return MakeError(TEXT("An asset with that name already exists in the requested folder."));

        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "CreateBlueprintAsset", "TheOtherSideAI: Create Blueprint"));
        Package->Modify();
        UBlueprint* Blueprint = FKismetEditorUtilities::CreateBlueprint(
            ParentClass, Package, FName(*AssetNameString), BPTYPE_Normal, FName(TEXT("TheOtherSideAI")));
        if (!Blueprint)
            return MakeError(TEXT("Unreal failed to create the Blueprint asset."));
        FAssetRegistryModule& RegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
        RegistryModule.Get().AssetCreated(Blueprint);
        Blueprint->MarkPackageDirty();
        FKismetEditorUtilities::CompileBlueprint(Blueprint);
        TArray<UPackage*> PackagesToSave;
        PackagesToSave.Add(Package);
        const bool bSaved = UEditorLoadingAndSavingUtils::SavePackages(PackagesToSave, true);

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), bSaved && Blueprint->Status != BS_Error);
        Result->SetStringField(TEXT("name"), Blueprint->GetName());
        Result->SetStringField(TEXT("object_path"), Blueprint->GetPathName());
        Result->SetStringField(TEXT("parent_class"), ParentClass->GetPathName());
        Result->SetStringField(TEXT("compile_status"), Blueprint->Status == BS_Error ? TEXT("Error") : TEXT("Compiled"));
        Result->SetBoolField(TEXT("saved"), bSaved);
        Result->SetStringField(TEXT("message"), bSaved && Blueprint->Status != BS_Error
            ? TEXT("Blueprint asset created, compiled, and saved.")
            : TEXT("Blueprint was created but compile or save did not complete successfully."));
        return Result;
    }

    TSharedPtr<FJsonObject> AddBlueprintVariable(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, VariableNameString, TypeName, DefaultValue;
        if (!Payload.IsValid() ||
            !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("variable_name"), VariableNameString) ||
            !Payload->TryGetStringField(TEXT("type"), TypeName))
            return MakeError(TEXT("object_path, variable_name, and type are required."));
        Payload->TryGetStringField(TEXT("default_value"), DefaultValue);
        if (!ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("Only project Blueprints under /Game can be modified."));
        if (VariableNameString.IsEmpty() || VariableNameString.Len() > 64 || VariableNameString.Contains(TEXT(" ")) ||
            VariableNameString.Contains(TEXT("/")) || VariableNameString.Contains(TEXT(".")))
            return MakeError(TEXT("variable_name must be a valid short identifier without spaces, dots, or slashes."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint)
            return MakeError(TEXT("The requested asset could not be loaded as a UBlueprint."));

        FEdGraphPinType PinType;
        const FString NormalizedType = TypeName.ToLower();
        if (NormalizedType == TEXT("bool")) PinType.PinCategory = UEdGraphSchema_K2::PC_Boolean;
        else if (NormalizedType == TEXT("int")) PinType.PinCategory = UEdGraphSchema_K2::PC_Int;
        else if (NormalizedType == TEXT("int64")) PinType.PinCategory = UEdGraphSchema_K2::PC_Int64;
        else if (NormalizedType == TEXT("float")) PinType.PinCategory = UEdGraphSchema_K2::PC_Float;
        else if (NormalizedType == TEXT("double")) PinType.PinCategory = UEdGraphSchema_K2::PC_Double;
        else if (NormalizedType == TEXT("string")) PinType.PinCategory = UEdGraphSchema_K2::PC_String;
        else if (NormalizedType == TEXT("name")) PinType.PinCategory = UEdGraphSchema_K2::PC_Name;
        else if (NormalizedType == TEXT("text")) PinType.PinCategory = UEdGraphSchema_K2::PC_Text;
        else if (NormalizedType == TEXT("vector"))
        {
            PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
            PinType.PinSubCategoryObject = TBaseStructure<FVector>::Get();
        }
        else if (NormalizedType == TEXT("rotator"))
        {
            PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
            PinType.PinSubCategoryObject = TBaseStructure<FRotator>::Get();
        }
        else if (NormalizedType == TEXT("transform"))
        {
            PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
            PinType.PinSubCategoryObject = TBaseStructure<FTransform>::Get();
        }
        else
            return MakeError(TEXT("Unsupported variable type. Allowed: bool, int, int64, float, double, string, name, text, vector, rotator, transform."));

        const FName VariableName(*VariableNameString);
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintVariable", "TheOtherSideAI: Add Blueprint Variable"));
        Blueprint->Modify();
        if (!FBlueprintEditorUtils::AddMemberVariable(Blueprint, VariableName, PinType, DefaultValue))
            return MakeError(TEXT("Unreal rejected the Blueprint variable. It may already exist or conflict with an inherited variable."));
        FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
        FKismetEditorUtilities::CompileBlueprint(Blueprint);
        TArray<UPackage*> PackagesToSave;
        PackagesToSave.Add(Blueprint->GetOutermost());
        const bool bSaved = UEditorLoadingAndSavingUtils::SavePackages(PackagesToSave, true);

        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), bSaved && Blueprint->Status != BS_Error);
        Result->SetStringField(TEXT("blueprint"), Blueprint->GetPathName());
        Result->SetStringField(TEXT("variable_name"), VariableName.ToString());
        Result->SetStringField(TEXT("type"), NormalizedType);
        Result->SetStringField(TEXT("compile_status"), Blueprint->Status == BS_Error ? TEXT("Error") : TEXT("Compiled"));
        Result->SetBoolField(TEXT("saved"), bSaved);
        Result->SetStringField(TEXT("message"), bSaved && Blueprint->Status != BS_Error
            ? TEXT("Blueprint variable added, Blueprint compiled, and asset saved.")
            : TEXT("Blueprint variable was added but compile or save did not complete successfully. Inspect the Blueprint compiler results before continuing."));
        return Result;
    }


    bool ParseBlueprintPinType(const FString& TypeName, FEdGraphPinType& OutType)
    {
        const FString Type = TypeName.ToLower();
        if (Type == TEXT("bool")) OutType.PinCategory = UEdGraphSchema_K2::PC_Boolean;
        else if (Type == TEXT("int")) OutType.PinCategory = UEdGraphSchema_K2::PC_Int;
        else if (Type == TEXT("int64")) OutType.PinCategory = UEdGraphSchema_K2::PC_Int64;
        else if (Type == TEXT("float")) OutType.PinCategory = UEdGraphSchema_K2::PC_Float;
        else if (Type == TEXT("double")) OutType.PinCategory = UEdGraphSchema_K2::PC_Double;
        else if (Type == TEXT("string")) OutType.PinCategory = UEdGraphSchema_K2::PC_String;
        else if (Type == TEXT("name")) OutType.PinCategory = UEdGraphSchema_K2::PC_Name;
        else if (Type == TEXT("text")) OutType.PinCategory = UEdGraphSchema_K2::PC_Text;
        else if (Type == TEXT("vector")) { OutType.PinCategory = UEdGraphSchema_K2::PC_Struct; OutType.PinSubCategoryObject = TBaseStructure<FVector>::Get(); }
        else if (Type == TEXT("rotator")) { OutType.PinCategory = UEdGraphSchema_K2::PC_Struct; OutType.PinSubCategoryObject = TBaseStructure<FRotator>::Get(); }
        else if (Type == TEXT("transform")) { OutType.PinCategory = UEdGraphSchema_K2::PC_Struct; OutType.PinSubCategoryObject = TBaseStructure<FTransform>::Get(); }
        else return false;
        return true;
    }

    TSharedPtr<FJsonObject> AddBlueprintVariableNode(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, GraphName, VariableName, NodeKind;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("graph_name"), GraphName) ||
            !Payload->TryGetStringField(TEXT("variable_name"), VariableName) ||
            !Payload->TryGetStringField(TEXT("node_kind"), NodeKind))
            return MakeError(TEXT("object_path, graph_name, variable_name, and node_kind are required."));
        if (!ObjectPath.StartsWith(TEXT("/Game/")) || VariableName.IsEmpty() ||
            (NodeKind != TEXT("get") && NodeKind != TEXT("set")))
            return MakeError(TEXT("Use a project Blueprint, a valid variable name, and node_kind get or set."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        UEdGraph* Graph = Blueprint ? FindBlueprintGraph(Blueprint, GraphName) : nullptr;
        if (!Blueprint || !Graph || !Graph->GetSchema() || !Graph->GetSchema()->IsA<UEdGraphSchema_K2>())
            return MakeError(TEXT("The project Blueprint or requested K2 graph could not be found."));
        const FName MemberName(*VariableName);
        bool bDeclared = false;
        for (const FBPVariableDescription& Variable : Blueprint->NewVariables)
            if (Variable.VarName == MemberName) { bDeclared = true; break; }
        if (!bDeclared)
            return MakeError(TEXT("Only variables declared on this Blueprint can be targeted. Inspect the Blueprint and add the variable first."));
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintVariableNode", "TheOtherSideAI: Add Variable Node"));
        Blueprint->Modify();
        Graph->Modify();
        UK2Node* NewNode = nullptr;
        if (NodeKind == TEXT("get"))
        {
            UK2Node_VariableGet* Getter = NewObject<UK2Node_VariableGet>(Graph);
            Getter->VariableReference.SetSelfMember(MemberName);
            NewNode = Getter;
        }
        else
        {
            UK2Node_VariableSet* Setter = NewObject<UK2Node_VariableSet>(Graph);
            Setter->VariableReference.SetSelfMember(MemberName);
            NewNode = Setter;
        }
        double X = 0, Y = 0;
        Payload->TryGetNumberField(TEXT("x"), X); Payload->TryGetNumberField(TEXT("y"), Y);
        if (!FMath::IsFinite(X) || !FMath::IsFinite(Y) || FMath::Abs(X) > 1000000 || FMath::Abs(Y) > 1000000)
            return MakeError(TEXT("Node coordinates must be finite and within the supported range."));
        NewNode->NodePosX = static_cast<int32>(X); NewNode->NodePosY = static_cast<int32>(Y);
        Graph->AddNode(NewNode, true, false);
        NewNode->CreateNewGuid(); NewNode->PostPlacedNewNode(); NewNode->AllocateDefaultPins();
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("Variable node was added, but Blueprint compilation or saving failed."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("node_guid"), NewNode->NodeGuid.ToString());
        Result->SetStringField(TEXT("node_kind"), NodeKind);
        Result->SetStringField(TEXT("variable_name"), VariableName);
        Result->SetStringField(TEXT("graph"), Graph->GetName());
        Result->SetStringField(TEXT("message"), TEXT("Blueprint variable node added, compiled, and saved."));
        return Result;
    }

    TSharedPtr<FJsonObject> AddBlueprintFunctionParameter(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, GraphName, ParameterName, TypeName, Direction;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("graph_name"), GraphName) ||
            !Payload->TryGetStringField(TEXT("parameter_name"), ParameterName) ||
            !Payload->TryGetStringField(TEXT("type"), TypeName) ||
            !Payload->TryGetStringField(TEXT("direction"), Direction))
            return MakeError(TEXT("object_path, graph_name, parameter_name, type, and direction are required."));
        if (!ObjectPath.StartsWith(TEXT("/Game/")) || ParameterName.IsEmpty() || ParameterName.Len() > 64 ||
            ParameterName.Contains(TEXT(" ")) || (Direction != TEXT("input") && Direction != TEXT("output")))
            return MakeError(TEXT("Use a valid project Blueprint, simple parameter name, and direction input or output."));
        FEdGraphPinType PinType;
        if (!ParseBlueprintPinType(TypeName, PinType))
            return MakeError(TEXT("Unsupported parameter type. Supported: bool, int, int64, float, double, string, name, text, vector, rotator, transform."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        UEdGraph* Graph = Blueprint ? FindBlueprintGraph(Blueprint, GraphName) : nullptr;
        if (!Blueprint || !Graph || !Graph->GetSchema() || !Graph->GetSchema()->IsA<UEdGraphSchema_K2>())
            return MakeError(TEXT("The project Blueprint or function graph could not be found."));
        bool bIsFunctionGraph = false;
        for (UEdGraph* Candidate : Blueprint->FunctionGraphs) if (Candidate == Graph) { bIsFunctionGraph = true; break; }
        if (!bIsFunctionGraph)
            return MakeError(TEXT("Parameters can only be added to a user-authored function graph."));
        UK2Node_FunctionEntry* Entry = nullptr;
        UK2Node_FunctionResult* ResultNode = nullptr;
        for (UEdGraphNode* Node : Graph->Nodes)
        {
            if (!Entry) Entry = Cast<UK2Node_FunctionEntry>(Node);
            if (!ResultNode) ResultNode = Cast<UK2Node_FunctionResult>(Node);
        }
        if (!Entry)
            return MakeError(TEXT("The function entry node is missing; recreate the function graph before adding parameters."));
        UEdGraphNode* TargetNode = Direction == TEXT("input") ? static_cast<UEdGraphNode*>(Entry) : static_cast<UEdGraphNode*>(ResultNode);
        if (!TargetNode)
        {
            ResultNode = NewObject<UK2Node_FunctionResult>(Graph);
            ResultNode->NodePosX = 400; ResultNode->NodePosY = 0;
            Graph->AddNode(ResultNode, true, false);
            ResultNode->CreateNewGuid(); ResultNode->PostPlacedNewNode(); ResultNode->AllocateDefaultPins();
            TargetNode = ResultNode;
        }
        const FName PinName(*ParameterName);
        if (TargetNode->FindPin(PinName))
            return MakeError(TEXT("A parameter with that name already exists in the selected function direction."));
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintFunctionParameter", "TheOtherSideAI: Add Function Parameter"));
        Blueprint->Modify(); Graph->Modify(); TargetNode->Modify();
        const EEdGraphPinDirection PinDirection = Direction == TEXT("input") ? EGPD_Output : EGPD_Input;
        UK2Node_EditablePinBase* EditableTarget = Cast<UK2Node_EditablePinBase>(TargetNode);
        if (!EditableTarget)
            return MakeError(TEXT("The selected function node does not support user-defined pins."));
        FText PinError;
        if (!EditableTarget->CanCreateUserDefinedPin(PinType, PinDirection, PinError))
            return MakeError(TEXT("Unreal rejected this function parameter type or direction."));
        if (!EditableTarget->CreateUserDefinedPin(PinName, PinType, PinDirection, false))
            return MakeError(TEXT("Unreal could not create the requested function parameter."));
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("Function parameter was added, but Blueprint compilation or saving failed."));
        TSharedPtr<FJsonObject> Json = MakeShared<FJsonObject>();
        Json->SetBoolField(TEXT("ok"), true);
        Json->SetStringField(TEXT("function"), Graph->GetName());
        Json->SetStringField(TEXT("parameter_name"), ParameterName);
        Json->SetStringField(TEXT("type"), TypeName.ToLower());
        Json->SetStringField(TEXT("direction"), Direction);
        Json->SetStringField(TEXT("message"), TEXT("Function parameter added, Blueprint compiled, and asset saved."));
        return Json;
    }

    TSharedPtr<FJsonObject> AddBlueprintComponent(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath, ComponentClassPath, VariableName, ParentComponentName;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) ||
            !Payload->TryGetStringField(TEXT("component_class_path"), ComponentClassPath) ||
            !Payload->TryGetStringField(TEXT("variable_name"), VariableName))
            return MakeError(TEXT("object_path, component_class_path, and variable_name are required."));
        Payload->TryGetStringField(TEXT("parent_component_name"), ParentComponentName);
        if (!ObjectPath.StartsWith(TEXT("/Game/")) || VariableName.IsEmpty() || VariableName.Len() > 64 ||
            VariableName.Contains(TEXT(" ")) || VariableName.Contains(TEXT("/")))
            return MakeError(TEXT("Use a project Blueprint and a simple component variable name."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        UClass* ComponentClass = LoadObject<UClass>(nullptr, *ComponentClassPath);
        if (!Blueprint || !ComponentClass || !ComponentClass->IsChildOf(UActorComponent::StaticClass()) ||
            ComponentClass->HasAnyClassFlags(CLASS_Abstract | CLASS_Deprecated | CLASS_NewerVersionExists))
            return MakeError(TEXT("The Blueprint or concrete ActorComponent class could not be loaded."));
        if (!Blueprint->SimpleConstructionScript)
            return MakeError(TEXT("This Blueprint does not support a Simple Construction Script."));
        USimpleConstructionScript* SCS = Blueprint->SimpleConstructionScript;
        for (USCS_Node* Existing : SCS->GetAllNodes())
            if (Existing && Existing->GetVariableName() == FName(*VariableName))
                return MakeError(TEXT("A component with that variable name already exists."));
        USCS_Node* ParentNode = nullptr;
        if (!ParentComponentName.IsEmpty())
        {
            for (USCS_Node* Existing : SCS->GetAllNodes())
                if (Existing && Existing->GetVariableName() == FName(*ParentComponentName)) { ParentNode = Existing; break; }
            if (!ParentNode)
                return MakeError(TEXT("The requested parent component was not found in this Blueprint."));
        }
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "AddBlueprintComponent", "TheOtherSideAI: Add Blueprint Component"));
        Blueprint->Modify(); SCS->Modify();
        USCS_Node* NewComponent = SCS->CreateNode(ComponentClass, FName(*VariableName));
        if (!NewComponent)
            return MakeError(TEXT("Unreal could not create the requested component template."));
        if (ParentNode) ParentNode->AddChildNode(NewComponent); else SCS->AddNode(NewComponent);
        if (!CompileAndSaveBlueprint(Blueprint))
            return MakeError(TEXT("Component was added, but Blueprint compilation or saving failed."));
        TSharedPtr<FJsonObject> Json = MakeShared<FJsonObject>();
        Json->SetBoolField(TEXT("ok"), true);
        Json->SetStringField(TEXT("component_name"), VariableName);
        Json->SetStringField(TEXT("component_class"), ComponentClass->GetPathName());
        Json->SetStringField(TEXT("parent_component"), ParentComponentName);
        Json->SetStringField(TEXT("message"), TEXT("Blueprint component added to the construction script, compiled, and saved."));
        return Json;
    }

    TSharedPtr<FJsonObject> SaveCurrentLevel()
    {
        if (!GEditor || !GEditor->GetEditorWorldContext().World())
            return MakeError(TEXT("No active Unreal Editor level is available."));
        const bool bSaved = UEditorLoadingAndSavingUtils::SaveDirtyPackages(true, false);
        if (!bSaved)
            return MakeError(TEXT("Unreal Editor did not complete saving the current level. Check the editor save prompt or output log."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("level"), GEditor->GetEditorWorldContext().World()->GetMapName());
        Result->SetStringField(TEXT("message"), TEXT("Dirty Unreal map packages saved successfully."));
        return Result;
    }

    TSharedPtr<FJsonObject> InspectBlueprint(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) || ObjectPath.IsEmpty())
            return MakeError(TEXT("object_path is required. Use an exact Blueprint object_path from list_unreal_assets."));
        if (!ObjectPath.StartsWith(TEXT("/Game/")))
            return MakeError(TEXT("Only project Blueprints under /Game can be inspected."));
        UBlueprint* Blueprint = LoadObject<UBlueprint>(nullptr, *ObjectPath);
        if (!Blueprint)
            return MakeError(TEXT("The requested asset could not be loaded as a UBlueprint."));
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("name"), Blueprint->GetName());
        Result->SetStringField(TEXT("object_path"), Blueprint->GetPathName());
        Result->SetStringField(TEXT("parent_class"), Blueprint->ParentClass ? Blueprint->ParentClass->GetPathName() : FString());
        Result->SetStringField(TEXT("generated_class"), Blueprint->GeneratedClass ? Blueprint->GeneratedClass->GetPathName() : FString());

        TArray<TSharedPtr<FJsonValue>> Variables;
        for (const FBPVariableDescription& Variable : Blueprint->NewVariables)
        {
            TSharedPtr<FJsonObject> Item = MakeShared<FJsonObject>();
            Item->SetStringField(TEXT("name"), Variable.VarName.ToString());
            Item->SetStringField(TEXT("category"), Variable.VarType.PinCategory.ToString());
            Item->SetStringField(TEXT("subcategory"), Variable.VarType.PinSubCategory.ToString());
            Item->SetStringField(TEXT("default_value"), Variable.DefaultValue);
            Item->SetBoolField(TEXT("is_public"), Variable.PropertyFlags & CPF_BlueprintVisible);
            Variables.Add(MakeShared<FJsonValueObject>(Item));
            if (Variables.Num() >= 200) break;
        }
        Result->SetArrayField(TEXT("variables"), Variables);

        TArray<TSharedPtr<FJsonValue>> GraphItems;
        auto AppendGraphs = [&GraphItems](const auto& SourceGraphs)
        {
            for (const auto& GraphReference : SourceGraphs)
            {
                UEdGraph* Graph = GraphReference;
                if (!IsValid(Graph)) continue;
                TSharedPtr<FJsonObject> GraphItem = MakeShared<FJsonObject>();
                GraphItem->SetStringField(TEXT("name"), Graph->GetName());
                GraphItem->SetStringField(TEXT("schema"), Graph->GetSchema() ? Graph->GetSchema()->GetClass()->GetName() : FString());
                TArray<TSharedPtr<FJsonValue>> Nodes;
                for (UEdGraphNode* Node : Graph->Nodes)
                {
                    if (!IsValid(Node)) continue;
                    TSharedPtr<FJsonObject> NodeItem = MakeShared<FJsonObject>();
                    NodeItem->SetStringField(TEXT("name"), Node->GetName());
                    NodeItem->SetStringField(TEXT("class"), Node->GetClass()->GetPathName());
                    NodeItem->SetStringField(TEXT("title"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
                    NodeItem->SetStringField(TEXT("guid"), Node->NodeGuid.ToString());
                    NodeItem->SetNumberField(TEXT("x"), Node->NodePosX);
                    NodeItem->SetNumberField(TEXT("y"), Node->NodePosY);
                    TArray<TSharedPtr<FJsonValue>> Pins;
                    for (UEdGraphPin* Pin : Node->Pins)
                    {
                        if (!Pin) continue;
                        TSharedPtr<FJsonObject> PinItem = MakeShared<FJsonObject>();
                        PinItem->SetStringField(TEXT("name"), Pin->PinName.ToString());
                        PinItem->SetStringField(TEXT("direction"), Pin->Direction == EGPD_Input ? TEXT("input") : TEXT("output"));
                        PinItem->SetStringField(TEXT("category"), Pin->PinType.PinCategory.ToString());
                        PinItem->SetStringField(TEXT("subcategory"), Pin->PinType.PinSubCategory.ToString());
                        PinItem->SetStringField(TEXT("default_value"), Pin->DefaultValue);
                        PinItem->SetNumberField(TEXT("links"), Pin->LinkedTo.Num());
                        Pins.Add(MakeShared<FJsonValueObject>(PinItem));
                        if (Pins.Num() >= 64) break;
                    }
                    NodeItem->SetArrayField(TEXT("pins"), Pins);
                    Nodes.Add(MakeShared<FJsonValueObject>(NodeItem));
                    if (Nodes.Num() >= 150) break;
                }
                GraphItem->SetNumberField(TEXT("node_count_returned"), Nodes.Num());
                GraphItem->SetArrayField(TEXT("nodes"), Nodes);
                GraphItems.Add(MakeShared<FJsonValueObject>(GraphItem));
                if (GraphItems.Num() >= 32) break;
            }
        };
        AppendGraphs(Blueprint->UbergraphPages);
        AppendGraphs(Blueprint->FunctionGraphs);
        AppendGraphs(Blueprint->MacroGraphs);
        AppendGraphs(Blueprint->DelegateSignatureGraphs);
        Result->SetArrayField(TEXT("graphs"), GraphItems);
        Result->SetStringField(TEXT("message"), TEXT("Blueprint graph structure inspected. This operation did not modify the asset."));
        return Result;
    }

    bool ReadVectorField(const TSharedPtr<FJsonObject>& Payload, const TCHAR* Field, FVector& OutVector, const FVector& DefaultValue)
    {
        OutVector = DefaultValue;
        const TSharedPtr<FJsonObject>* VectorObject = nullptr;
        if (!Payload.IsValid() || !Payload->TryGetObjectField(Field, VectorObject) || !VectorObject || !VectorObject->IsValid()) return true;
        double X = DefaultValue.X, Y = DefaultValue.Y, Z = DefaultValue.Z;
        (*VectorObject)->TryGetNumberField(TEXT("x"), X);
        (*VectorObject)->TryGetNumberField(TEXT("y"), Y);
        (*VectorObject)->TryGetNumberField(TEXT("z"), Z);
        if (!FMath::IsFinite(X) || !FMath::IsFinite(Y) || !FMath::IsFinite(Z)) return false;
        OutVector = FVector(X, Y, Z);
        return true;
    }

    TSharedPtr<FJsonObject> SpawnActor(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ClassPath;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("class_path"), ClassPath) || ClassPath.IsEmpty())
            return MakeError(TEXT("class_path is required; use an actor class path such as /Script/Engine.StaticMeshActor."));
        UClass* ActorClass = LoadObject<UClass>(nullptr, *ClassPath);
        if (!ActorClass || !ActorClass->IsChildOf(AActor::StaticClass()) || ActorClass->HasAnyClassFlags(CLASS_Abstract | CLASS_Deprecated | CLASS_NewerVersionExists))
            return MakeError(TEXT("The requested class is not a loadable, non-abstract Actor class."));
        UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        if (!World || World->WorldType != EWorldType::Editor) return MakeError(TEXT("No editable Unreal Editor world is available."));
        FVector Location = FVector::ZeroVector, RotationVector = FVector::ZeroVector, Scale = FVector::OneVector;
        if (!ReadVectorField(Payload, TEXT("location"), Location, FVector::ZeroVector) ||
            !ReadVectorField(Payload, TEXT("rotation"), RotationVector, FVector::ZeroVector) ||
            !ReadVectorField(Payload, TEXT("scale"), Scale, FVector::OneVector))
            return MakeError(TEXT("Transform values must be finite numbers."));
        if (FMath::Abs(Location.X) > 10000000 || FMath::Abs(Location.Y) > 10000000 || FMath::Abs(Location.Z) > 10000000)
            return MakeError(TEXT("Actor location exceeds the safe world-coordinate limit."));
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "SpawnActor", "TheOtherSideAI: Spawn Actor"));
        FActorSpawnParameters Params;
        Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AdjustIfPossibleButAlwaysSpawn;
        AActor* Actor = World->SpawnActor<AActor>(ActorClass, FTransform(FRotator::MakeFromEuler(RotationVector), Location, Scale), Params);
        if (!Actor) return MakeError(TEXT("Unreal failed to spawn the requested actor."));
        Actor->SetActorLabel(ActorClass->GetName());
        Actor->MarkPackageDirty();
        if (GEditor) GEditor->RedrawLevelEditingViewports();
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("name"), Actor->GetName());
        Result->SetStringField(TEXT("label"), Actor->GetActorLabel());
        Result->SetStringField(TEXT("class"), Actor->GetClass()->GetPathName());
        Result->SetStringField(TEXT("object_path"), Actor->GetPathName());
        Result->SetStringField(TEXT("message"), TEXT("Actor spawned. Save the level to persist it."));
        return Result;
    }

    TSharedPtr<FJsonObject> SetActorTransform(const TSharedPtr<FJsonObject>& Payload)
    {
        FString ObjectPath;
        if (!Payload.IsValid() || !Payload->TryGetStringField(TEXT("object_path"), ObjectPath) || ObjectPath.IsEmpty())
            return MakeError(TEXT("object_path is required; use an exact path from get_level_actors."));
        UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        if (!World || World->WorldType != EWorldType::Editor || !World->GetCurrentLevel())
            return MakeError(TEXT("No editable Unreal Editor level is available."));
        AActor* Target = nullptr;
        for (AActor* Actor : World->GetCurrentLevel()->Actors)
            if (IsValid(Actor) && Actor->GetPathName() == ObjectPath) { Target = Actor; break; }
        if (!Target) return MakeError(TEXT("Actor was not found in the current editor level."));
        FVector Location = Target->GetActorLocation();
        FVector RotationVector = Target->GetActorRotation().Euler();
        FVector Scale = Target->GetActorScale3D();
        if (!ReadVectorField(Payload, TEXT("location"), Location, Location) ||
            !ReadVectorField(Payload, TEXT("rotation"), RotationVector, RotationVector) ||
            !ReadVectorField(Payload, TEXT("scale"), Scale, Scale))
            return MakeError(TEXT("Transform values must be finite numbers."));
        if (FMath::Abs(Location.X) > 10000000 || FMath::Abs(Location.Y) > 10000000 || FMath::Abs(Location.Z) > 10000000)
            return MakeError(TEXT("Actor location exceeds the safe world-coordinate limit."));
        const FScopedTransaction Transaction(NSLOCTEXT("TheOtherSideAI", "SetActorTransform", "TheOtherSideAI: Transform Actor"));
        Target->Modify();
        Target->SetActorTransform(FTransform(FRotator::MakeFromEuler(RotationVector), Location, Scale), false, nullptr, ETeleportType::TeleportPhysics);
        Target->MarkPackageDirty();
        if (GEditor) GEditor->RedrawLevelEditingViewports();
        TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("ok"), true);
        Result->SetStringField(TEXT("object_path"), Target->GetPathName());
        Result->SetStringField(TEXT("label"), Target->GetActorLabel());
        Result->SetStringField(TEXT("message"), TEXT("Actor transform updated. Save the level to persist it."));
        return Result;
    }

    FString SerializeJson(const TSharedPtr<FJsonObject>& Object)
    {
        FString Output;
        const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Output);
        FJsonSerializer::Serialize(Object.ToSharedRef(), Writer);
        return Output;
    }

    class FTheOtherSideAIBridge final : public FRunnable
    {
    public:
        bool Start()
        {
            const FString ConfigPath = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Config/TheOtherSideAI/bridge.json"));
            FString ConfigText;
            if (!FFileHelper::LoadFileToString(ConfigText, *ConfigPath))
            {
                UE_LOG(LogTheOtherSideAI, Warning, TEXT("Bridge config not found at %s. Configure the desktop app and restart the editor."), *ConfigPath);
                return false;
            }

            TSharedPtr<FJsonObject> Config;
            const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(ConfigText);
            if (!FJsonSerializer::Deserialize(Reader, Config) || !Config.IsValid())
            {
                UE_LOG(LogTheOtherSideAI, Error, TEXT("Bridge config is not valid JSON."));
                return false;
            }

            Token = Config->GetStringField(TEXT("token"));
            if (Token.Len() < 32)
            {
                UE_LOG(LogTheOtherSideAI, Error, TEXT("Bridge token is missing or too short."));
                return false;
            }

            ISocketSubsystem* Sockets = ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM);
            if (!Sockets) return false;
            Listener = Sockets->CreateSocket(NAME_Stream, TEXT("TheOtherSideAIListener"), false);
            if (!Listener) return false;

            TSharedRef<FInternetAddr> Address = Sockets->CreateInternetAddr();
            bool bValid = false;
            Address->SetIp(TEXT("127.0.0.1"), bValid);
            Address->SetPort(BridgePort);
            if (!bValid || !Listener->SetReuseAddr(true) || !Listener->Bind(*Address) || !Listener->Listen(4))
            {
                UE_LOG(LogTheOtherSideAI, Error, TEXT("Could not bind the localhost bridge on 127.0.0.1:%u."), BridgePort);
                Sockets->DestroySocket(Listener);
                Listener = nullptr;
                return false;
            }

            Thread = FRunnableThread::Create(this, TEXT("TheOtherSideAI_Bridge"), 0, TPri_Normal);
            UE_LOG(LogTheOtherSideAI, Display, TEXT("Authenticated localhost bridge listening on 127.0.0.1:%u."), BridgePort);
            return Thread != nullptr;
        }

        virtual uint32 Run() override
        {
            while (!bStopRequested)
            {
                if (!Listener || !Listener->Wait(ESocketWaitConditions::WaitForRead, FTimespan::FromMilliseconds(250)))
                    continue;

                FSocket* Client = Listener->Accept(TEXT("TheOtherSideAIClient"));
                if (!Client) continue;
                Client->SetNonBlocking(false);

                uint8 Buffer[MaxRequestBytes + 1] = {};
                FString Request;
                while (!bStopRequested && Request.Len() < MaxRequestBytes)
                {
                    int32 BytesRead = 0;
                    if (!Client->Recv(Buffer, MaxRequestBytes, BytesRead, ESocketReceiveFlags::None) || BytesRead <= 0)
                        break;
                    Buffer[BytesRead] = 0;
                    Request += FString(UTF8_TO_TCHAR(reinterpret_cast<const char*>(Buffer)));
                    if (Request.Contains(TEXT("\n"))) break;
                }

                FString Response = TEXT("{\"ok\":false,\"error\":\"invalid_request\"}\n");
                TArray<FString> Lines;
                Request.ParseIntoArrayLines(Lines);
                if (Lines.Num() > 0)
                {
                    TSharedPtr<FJsonObject> Payload;
                    const TSharedRef<TJsonReader<>> JsonReader = TJsonReaderFactory<>::Create(Lines[0]);
                    if (FJsonSerializer::Deserialize(JsonReader, Payload) && Payload.IsValid())
                    {
                        const FString SuppliedToken = Payload->GetStringField(TEXT("token"));
                        const FString Command = Payload->GetStringField(TEXT("command"));
                        if (SuppliedToken != Token)
                        {
                            Response = SerializeJson(MakeError(TEXT("unauthorized"))) + TEXT("\n");
                        }
                        else if (Command == TEXT("ping"))
                        {
                            TSharedPtr<FJsonObject> Ping = MakeShared<FJsonObject>();
                            Ping->SetBoolField(TEXT("ok"), true);
                            Ping->SetStringField(TEXT("plugin"), TEXT("TheOtherSideAI"));
                            Ping->SetStringField(TEXT("version"), TEXT("1.2.0"));
                            TArray<TSharedPtr<FJsonValue>> Capabilities;
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("ping")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("get_project_info")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("list_assets")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("get_level_actors")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("inspect_asset")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("spawn_actor")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("set_actor_transform")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("inspect_blueprint")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("save_current_level")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_variable")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("create_blueprint_asset")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("create_blueprint_function")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_call_function_node")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("connect_blueprint_pins")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_event_node")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_variable_node")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_function_parameter")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("add_blueprint_component")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("compile_blueprint")));
                            Capabilities.Add(MakeShared<FJsonValueString>(TEXT("import_skeletal_asset")));
                            Ping->SetArrayField(TEXT("capabilities"), Capabilities);
                            Response = SerializeJson(Ping) + TEXT("\n");
                        }
                        else if (Command == TEXT("get_project_info") || Command == TEXT("list_assets") || Command == TEXT("get_level_actors") || Command == TEXT("inspect_asset") || Command == TEXT("spawn_actor") || Command == TEXT("set_actor_transform") || Command == TEXT("inspect_blueprint") || Command == TEXT("save_current_level") || Command == TEXT("add_blueprint_variable") || Command == TEXT("create_blueprint_asset") || Command == TEXT("create_blueprint_function") || Command == TEXT("add_blueprint_call_function_node") || Command == TEXT("connect_blueprint_pins") || Command == TEXT("add_blueprint_event_node") || Command == TEXT("add_blueprint_variable_node") || Command == TEXT("add_blueprint_function_parameter") || Command == TEXT("add_blueprint_component") || Command == TEXT("compile_blueprint") || Command == TEXT("import_skeletal_asset"))
                        {
                            TSharedPtr<FJsonObject> CommandResult;
                            FEvent* Completed = FPlatformProcess::GetSynchEventFromPool(true);
                            AsyncTask(ENamedThreads::GameThread, [Command, Payload, &CommandResult, Completed]()
                            {
                                if (Command == TEXT("get_project_info")) CommandResult = GetProjectInfo();
                                else if (Command == TEXT("list_assets")) CommandResult = ListAssets(Payload);
                                else if (Command == TEXT("get_level_actors")) CommandResult = GetLevelActors(Payload);
                                else if (Command == TEXT("inspect_asset")) CommandResult = InspectAsset(Payload);
                                else if (Command == TEXT("spawn_actor")) CommandResult = SpawnActor(Payload);
                                else if (Command == TEXT("set_actor_transform")) CommandResult = SetActorTransform(Payload);
                                else if (Command == TEXT("inspect_blueprint")) CommandResult = InspectBlueprint(Payload);
                                else if (Command == TEXT("save_current_level")) CommandResult = SaveCurrentLevel();
                                else if (Command == TEXT("add_blueprint_variable")) CommandResult = AddBlueprintVariable(Payload);
                                else if (Command == TEXT("create_blueprint_asset")) CommandResult = CreateBlueprintAsset(Payload);
                                else if (Command == TEXT("create_blueprint_function")) CommandResult = CreateBlueprintFunction(Payload);
                                else if (Command == TEXT("add_blueprint_call_function_node")) CommandResult = AddBlueprintCallFunctionNode(Payload);
                                else if (Command == TEXT("connect_blueprint_pins")) CommandResult = ConnectBlueprintPins(Payload);
                                else if (Command == TEXT("add_blueprint_event_node")) CommandResult = AddBlueprintEventNode(Payload);
                                else if (Command == TEXT("add_blueprint_variable_node")) CommandResult = AddBlueprintVariableNode(Payload);
                                else if (Command == TEXT("add_blueprint_function_parameter")) CommandResult = AddBlueprintFunctionParameter(Payload);
                                else if (Command == TEXT("add_blueprint_component")) CommandResult = AddBlueprintComponent(Payload);
                                else if (Command == TEXT("import_skeletal_asset")) CommandResult = ImportSkeletalAsset(Payload);
                                else CommandResult = CompileBlueprintWithDiagnostics(Payload);
                                Completed->Trigger();
                            });
                            Completed->Wait();
                            FPlatformProcess::ReturnSynchEventToPool(Completed);
                            Response = SerializeJson(CommandResult) + TEXT("\n");
                        }
                        else
                        {
                            Response = SerializeJson(MakeError(TEXT("unknown_command"))) + TEXT("\n");
                        }
                    }
                }

                FTCHARToUTF8 Encoded(*Response);
                int32 Sent = 0;
                Client->Send(reinterpret_cast<const uint8*>(Encoded.Get()), Encoded.Length(), Sent);
                Client->Close();
                ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM)->DestroySocket(Client);
            }
            return 0;
        }

        virtual void Stop() override { bStopRequested = true; }

        void Shutdown()
        {
            bStopRequested = true;
            if (Thread)
            {
                Thread->WaitForCompletion();
                delete Thread;
                Thread = nullptr;
            }
            if (Listener)
            {
                Listener->Close();
                ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM)->DestroySocket(Listener);
                Listener = nullptr;
            }
        }

        ~FTheOtherSideAIBridge() { Shutdown(); }

    private:
        FSocket* Listener = nullptr;
        FRunnableThread* Thread = nullptr;
        FString Token;
        FThreadSafeBool bStopRequested = false;
    };
}

class FTheOtherSideAIModule final : public IModuleInterface
{
public:
    virtual void StartupModule() override
    {
        Bridge = MakeUnique<FTheOtherSideAIBridge>();
        if (!Bridge->Start())
        {
            UE_LOG(LogTheOtherSideAI, Warning, TEXT("The Other Side AI bridge did not start. Configure the desktop app, enable the plugin, then restart Unreal Editor."));
        }
    }

    virtual void ShutdownModule() override
    {
        if (Bridge) Bridge->Shutdown();
        Bridge.Reset();
    }

private:
    TUniquePtr<FTheOtherSideAIBridge> Bridge;
};

IMPLEMENT_MODULE(FTheOtherSideAIModule, TheOtherSideAI)
