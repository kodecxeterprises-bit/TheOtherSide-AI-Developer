#include "Modules/ModuleManager.h"
#include "HAL/Runnable.h"
#include "HAL/RunnableThread.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformTime.h"
#include "HAL/ThreadSafeBool.h"
#include "Sockets.h"
#include "SocketSubsystem.h"
#include "IPAddress.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Dom/JsonObject.h"
#include "Misc/Paths.h"
#include "Misc/FileHelper.h"
#include "Misc/App.h"
#include "Misc/EngineVersion.h"

namespace
{
    constexpr uint16 BridgePort = 47831;
    constexpr int32 MaxRequestBytes = 16 * 1024;
    constexpr double ClientTimeoutSeconds = 2.0;

    FString JsonString(const FString& Value)
    {
        TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
        Object->SetStringField(TEXT("v"), Value);
        FString Serialized;
        const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Serialized);
        FJsonSerializer::Serialize(Object, Writer);
        return Serialized.Mid(5, Serialized.Len() - 6);
    }

    FString Response(bool bOk, const FString& Fields)
    {
        return FString::Printf(TEXT("{\"ok\":%s,%s}\n"), bOk ? TEXT("true") : TEXT("false"), *Fields);
    }

    bool ConstantTimeEquals(const FString& A, const FString& B)
    {
        FTCHARToUTF8 UA(*A), UB(*B);
        const int32 MaxLength = FMath::Max(UA.Length(), UB.Length());
        uint32 Difference = static_cast<uint32>(UA.Length() ^ UB.Length());
        for (int32 I = 0; I < MaxLength; ++I)
        {
            const uint8 CA = I < UA.Length() ? static_cast<uint8>(UA.Get()[I]) : 0;
            const uint8 CB = I < UB.Length() ? static_cast<uint8>(UB.Get()[I]) : 0;
            Difference |= static_cast<uint32>(CA ^ CB);
        }
        return Difference == 0;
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
                if (!Listener || !Listener->WaitForPendingConnection(bPending, FTimespan::FromMilliseconds(200)) || !bPending)
                    continue;
                FSocket* Client = Listener->Accept(TEXT("TheOtherSideAI client"));
                if (!Client) continue;
                Client->SetNonBlocking(true);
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
            int32 Offset = 0;
            while (Offset < Utf8.Length() && !bStopping)
            {
                int32 Sent = 0;
                if (!Client->Send(reinterpret_cast<const uint8*>(Utf8.Get()) + Offset, Utf8.Length() - Offset, Sent) || Sent <= 0) break;
                Offset += Sent;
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
                SendText(Client, Response(false, TEXT("\"error\":\"invalid_or_oversized_request\"")));
                return;
            }

            Bytes.Add(0);
            FString Raw = UTF8_TO_TCHAR(reinterpret_cast<const char*>(Bytes.GetData()));
            Raw.TrimStartAndEndInline();
            TSharedPtr<FJsonObject> Request;
            const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Raw);
            if (!FJsonSerializer::Deserialize(Reader, Request) || !Request.IsValid())
            {
                SendText(Client, Response(false, TEXT("\"error\":\"invalid_json\"")));
                return;
            }

            FString SuppliedToken, Command;
            if (!Request->TryGetStringField(TEXT("token"), SuppliedToken) ||
                !Request->TryGetStringField(TEXT("command"), Command) ||
                !ConstantTimeEquals(SuppliedToken, Token))
            {
                SendText(Client, Response(false, TEXT("\"error\":\"unauthorized\"")));
                return;
            }

            if (Command == TEXT("ping"))
                SendText(Client, Response(true, TEXT("\"version\":\"3.0.0\",\"service\":\"TheOtherSideAI\"")));
            else if (Command == TEXT("get_capabilities"))
                SendText(Client, Response(true, TEXT("\"capabilities\":[\"ping\",\"get_capabilities\",\"get_project_info\"],\"execution\":\"read_only\"")));
            else if (Command == TEXT("get_project_info"))
            {
                const FString Fields = FString::Printf(TEXT("\"project_name\":%s,\"project_dir\":%s,\"engine_version\":%s"),
                    *JsonString(FApp::GetProjectName()),
                    *JsonString(FPaths::ConvertRelativePathToFull(FPaths::ProjectDir())),
                    *JsonString(FEngineVersion::Current().ToString()));
                SendText(Client, Response(true, Fields));
            }
            else SendText(Client, Response(false, TEXT("\"error\":\"unsupported_command\"")));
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
        if (!FJsonSerializer::Deserialize(Reader, Json) || !Json.IsValid() ||
            !Json->TryGetStringField(TEXT("token"), Token) || Token.Len() < 32)
        {
            UE_LOG(LogTemp, Error, TEXT("TheOtherSideAI: invalid bridge config; token must be at least 32 characters."));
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