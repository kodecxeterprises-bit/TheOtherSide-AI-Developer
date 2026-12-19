#include "Modules/ModuleManager.h"
#include "HAL/Runnable.h"
#include "HAL/RunnableThread.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformTime.h"
#include "Sockets.h"
#include "SocketSubsystem.h"
#include "IPAddress.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Dom/JsonObject.h"
#include "Misc/Paths.h"
#include "Misc/FileHelper.h"
#include "Misc/ScopeLock.h"
#include "Async/Async.h"
#include "Engine/Engine.h"
#include "Engine/World.h"
#include "GameFramework/WorldSettings.h"

namespace
{
    constexpr uint16 BridgePort = 47831;
    constexpr int32 MaxRequestBytes = 16 * 1024;
    constexpr double ClientTimeoutSeconds = 2.0;

    FString EscapeJson(const FString& Value)
    {
        FString Out;
        TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
        Object->SetStringField(TEXT("value"), Value);
        FString Serialized;
        TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Serialized);
        FJsonSerializer::Serialize(Object, Writer);
        const FString Prefix = TEXT("{\"value\":");
        const FString Suffix = TEXT("}");
        return Serialized.StartsWith(Prefix) && Serialized.EndsWith(Suffix)
            ? Serialized.Mid(Prefix.Len(), Serialized.Len() - Prefix.Len() - Suffix.Len())
            : TEXT("\"\"");
    }

    FString MakeResponse(bool bOk, const FString& BodyFields)
    {
        return FString::Printf(TEXT("{\"ok\":%s,%s}\n"), bOk ? TEXT("true") : TEXT("false"), *BodyFields);
    }

    class FBridgeServer final : public FRunnable
    {
    public:
        explicit FBridgeServer(FString InToken) : Token(MoveTemp(InToken)) {}
        ~FBridgeServer() override { Stop(); }

        bool Start()
        {
            ISocketSubsystem* Subsystem = ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM);
            if (!Subsystem) return false;
            Listener = Subsystem->CreateSocket(NAME_Stream, TEXT("TheOtherSideAI loopback listener"), false);
            if (!Listener) return false;
            Listener->SetReuseAddr(true);
            Listener->SetNonBlocking(false);
            TSharedRef<FInternetAddr> Address = Subsystem->CreateInternetAddr();
            bool bValid = false;
            Address->SetIp(TEXT("127.0.0.1"), bValid);
            Address->SetPort(BridgePort);
            if (!bValid || !Listener->Bind(*Address) || !Listener->Listen(8))
            {
                Subsystem->DestroySocket(Listener);
                Listener = nullptr;
                return false;
            }
            bStopping = false;
            Thread = FRunnableThread::Create(this, TEXT("TheOtherSideAI_Bridge"), 0, TPri_BelowNormal);
            if (!Thread) { Stop(); return false; }
            return true;
        }

        void Stop() override
        {
            bStopping = true;
            if (Listener) Listener->Close();
            if (Thread) { Thread->WaitForCompletion(); delete Thread; Thread = nullptr; }
            if (Listener)
            {
                ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM)->DestroySocket(Listener);
                Listener = nullptr;
            }
        }

        uint32 Run() override
        {
            while (!bStopping)
            {
                bool bPending = false;
                if (!Listener || !Listener->WaitForPendingConnection(bPending, FTimespan::FromMilliseconds(250)) || !bPending)
                    continue;

                FSocket* Client = Listener->Accept(TEXT("TheOtherSideAI client"));
                if (!Client) continue;
                Client->SetNonBlocking(true);
                Client->SetRecvErr();
                HandleClient(Client);
                Client->Close();
                ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM)->DestroySocket(Client);
            }
            return 0;
        }

    private:
        FString Token;
        FSocket* Listener = nullptr;
        FRunnableThread* Thread = nullptr;
        FThreadSafeBool bStopping = false;

        void SendText(FSocket* Client, const FString& Text)
        {
            FTCHARToUTF8 Utf8(*Text);
            int32 SentTotal = 0;
            const int32 Total = Utf8.Length();
            while (SentTotal < Total && !bStopping)
            {
                int32 Sent = 0;
                if (!Client->Send(reinterpret_cast<const uint8*>(Utf8.Get()) + SentTotal, Total - SentTotal, Sent) || Sent <= 0) break;
                SentTotal += Sent;
            }
        }

        void HandleClient(FSocket* Client)
        {
            TArray<uint8> Bytes;
            Bytes.Reserve(1024);
            const double Deadline = FPlatformTime::Seconds() + ClientTimeoutSeconds;
            uint8 Buffer[1024];
            while (!bStopping && FPlatformTime::Seconds() < Deadline && Bytes.Num() <= MaxRequestBytes)
            {
                uint32 Pending = 0;
                if (Client->HasPendingData(Pending) && Pending > 0)
                {
                    int32 Read = 0;
                    const int32 Want = FMath::Min<int32>(static_cast<int32>(Pending), sizeof(Buffer));
                    if (!Client->Recv(Buffer, Want, Read, ESocketReceiveFlags::None) || Read <= 0) break;
                    Bytes.Append(Buffer, Read);
                    if (Bytes.Contains(static_cast<uint8>('\n'))) break;
                }
                else FPlatformProcess::Sleep(0.01f);
            }
            if (Bytes.Num() == 0 || Bytes.Num() > MaxRequestBytes || !Bytes.Contains(static_cast<uint8>('\n')))
            {
                SendText(Client, MakeResponse(false, TEXT("\"error\":\"invalid_or_oversized_request\"")));
                return;
            }

            FString Raw = FString(UTF8_TO_TCHAR(reinterpret_cast<const char*>(Bytes.GetData())));
            Raw.TrimStartAndEndInline();
            TSharedPtr<FJsonObject> Request;
            const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Raw);
            if (!FJsonSerializer::Deserialize(Reader, Request) || !Request.IsValid())
            {
                SendText(Client, MakeResponse(false, TEXT("\"error\":\"invalid_json\"")));
                return;
            }

            FString SuppliedToken, Command;
            if (!Request->TryGetStringField(TEXT("token"), SuppliedToken) || !Request->TryGetStringField(TEXT("command"), Command) || !ConstantTimeEquals(SuppliedToken, Token))
            {
                SendText(Client, MakeResponse(false, TEXT("\"error\":\"unauthorized\"")));
                return;
            }

            if (Command == TEXT("ping"))
            {
                SendText(Client, MakeResponse(true, TEXT("\"version\":\"3.0.0\",\"service\":\"TheOtherSideAI\"")));
            }
            else if (Command == TEXT("get_capabilities"))
            {
                SendText(Client, MakeResponse(true, TEXT("\"capabilities\":[\"ping\",\"get_capabilities\",\"get_project_info\"],\"execution\":\"read_only\"")));
            }
            else if (Command == TEXT("get_project_info"))
            {
                const FString ProjectName = FApp::GetProjectName();
                const FString ProjectDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir());
                const FString EngineVersion = FEngineVersion::Current().ToString();
                const FString Fields = FString::Printf(TEXT("\"project_name\":%s,\"project_dir\":%s,\"engine_version\":%s"),
                    *EscapeJson(ProjectName), *EscapeJson(ProjectDir), *EscapeJson(EngineVersion));
                SendText(Client, MakeResponse(true, Fields));
            }
            else
            {
                SendText(Client, MakeResponse(false, TEXT("\"error\":\"unsupported_command\"")));
            }
        }

        static bool ConstantTimeEquals(const FString& A, const FString& B)
        {
            FTCHARToUTF8 UA(*A), UB(*B);
            const int32 Max = FMath::Max(UA.Length(), UB.Length());
            uint8 Difference = static_cast<uint8>(UA.Length() ^ UB.Length());
            for (int32 Index = 0; Index < Max; ++Index)
            {
                const uint8 CA = Index < UA.Length() ? static_cast<uint8>(UA.Get()[Index]) : 0;
                const uint8 CB = Index < UB.Length() ? static_cast<uint8>(UB.Get()[Index]) : 0;
                Difference |= CA ^ CB;
            }
            return Difference == 0;
        }
    };
}

class FTheOtherSideAIModule final : public IModuleInterface
{
public:
    void StartupModule() override
    {
        const FString ConfigPath = FPaths::ProjectSavedDir() / TEXT("Config/TheOtherSideAI/bridge.json");
        FString Config;
        if (!FFileHelper::LoadFileToString(Config, *ConfigPath))
        {
            UE_LOG(LogTemp, Warning, TEXT("TheOtherSideAI: bridge config missing: %s"), *ConfigPath);
            return;
        }
        TSharedPtr<FJsonObject> Json;
        const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Config);
        FString Token;
        if (!FJsonSerializer::Deserialize(Reader, Json) || !Json.IsValid() || !Json->TryGetStringField(TEXT("token"), Token) || Token.Len() < 32)
        {
            UE_LOG(LogTemp, Error, TEXT("TheOtherSideAI: invalid bridge config; expected a token of at least 32 characters."));
            return;
        }
        Server = MakeUnique<FBridgeServer>(Token);
        if (!Server->Start())
        {
            UE_LOG(LogTemp, Error, TEXT("TheOtherSideAI: failed to start loopback bridge on 127.0.0.1:%d"), BridgePort);
            Server.Reset();
        }
        else UE_LOG(LogTemp, Display, TEXT("TheOtherSideAI: authenticated loopback bridge listening on 127.0.0.1:%d"), BridgePort);
    }

    void ShutdownModule() override { Server.Reset(); }

private:
    TUniquePtr<FBridgeServer> Server;
};

IMPLEMENT_MODULE(FTheOtherSideAIModule, TheOtherSideAI)