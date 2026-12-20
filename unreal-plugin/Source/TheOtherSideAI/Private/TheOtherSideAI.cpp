#include "Modules/ModuleManager.h"
#include "HAL/Runnable.h"
#include "HAL/RunnableThread.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformFileManager.h"
#include "Misc/Paths.h"
#include "Misc/FileHelper.h"
#include "Misc/CommandLine.h"
#include "Sockets.h"
#include "SocketSubsystem.h"
#include "IPAddress.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Dom/JsonObject.h"

DEFINE_LOG_CATEGORY_STATIC(LogTheOtherSideAI, Log, All);

namespace
{
    constexpr uint32 BridgePort = 47831;
    constexpr int32 MaxRequestBytes = 8192;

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
                int32 BytesRead = 0;
                FString Request;
                while (!bStopRequested && Request.Len() < MaxRequestBytes)
                {
                    BytesRead = 0;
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
                        if (SuppliedToken == Token && Command == TEXT("ping"))
                        {
                            Response = TEXT("{\"ok\":true,\"plugin\":\"TheOtherSideAI\",\"version\":\"0.1.0\",\"capabilities\":[\"ping\"]}\n");
                        }
                        else if (SuppliedToken != Token)
                        {
                            Response = TEXT("{\"ok\":false,\"error\":\"unauthorized\"}\n");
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
