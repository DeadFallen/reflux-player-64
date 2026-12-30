#include "DGFemme.h"
#include "DGAssets.h"
#include "Components/StaticMeshComponent.h"
#include "Camera/PlayerCameraManager.h"
#include "GameFramework/PlayerController.h"
#include "Engine/World.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "DGData.h"
#include "Engine/Texture2D.h"
#include "DGCrumb.h"
#include "MediaPlayer.h"
#include "HAL/IConsoleManager.h"
#include "MediaTexture.h"
#include "Misc/Paths.h"
#include "UObject/ConstructorHelpers.h"

ADGFemme::ADGFemme()
{
	PrimaryActorTick.bCanEverTick = true;
	Plane = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Plane"));
	RootComponent = Plane;
	static ConstructorHelpers::FObjectFinder<UStaticMesh> M(TEXT("/Engine/BasicShapes/Plane.Plane"));
	Plane->SetStaticMesh(M.Object);
	// Size and place of the game's own "PlaneMovie".
	Plane->SetRelativeRotation(FRotator(0.f, 0.f, 90.f));
	Plane->SetRelativeScale3D(FVector(2.816f, 1.584f, 1.f));
	Plane->SetCastShadow(false);
	Plane->SetRenderCustomDepth(true);
	Plane->SetCustomDepthStencilValue(1);
	Plane->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	for (int32 I = 1; I <= 7; ++I) StandbyMovies.Add(FString::Printf(TEXT("STANDBY_A_TYPEA_20261014/T_FAM_STANDBY_A_TYPEA_%02d/T_FAM_STANDBY_A_TYPEA_%02d"), I, I));
}

void ADGFemme::BeginPlay()
{
	Super::BeginPlay();
	Plane->SetWorldRotation(FRotator(0.f, 0.f, 90.f)); Home = GetActorLocation();
	Mat = FDGAssets::Fill(Plane->CreateDynamicMaterialInstance(0));
	for (int32 I = 0; I < 2; ++I)
	{
		Players[I] = NewObject<UMediaPlayer>(this);
		Players[I]->PlayOnOpen = true;
		NewTexture(I);
	}
	// DA_FamMouthTable: which mouths lie where, frame by frame
	if (const FJObj J = FDGData::LoadJson(TEXT("FamMouth.json"))) for (const auto& KV : J->Values)
	{
		const FJObj C = KV.Value->AsObject(); FDGMouthClip& Cl = Clips.Add(FName(*FString(KV.Key))); Cl.N = C->GetIntegerField(TEXT("n")); Cl.Rate = C->GetNumberField(TEXT("r"));
		for (int32 K = 0; K < 2; ++K)
		{
			const FJObj H = C->GetObjectField(K ? TEXT("l") : TEXT("s")); FDGMouthShape& X = Cl.S[K]; X.Rect = FLinearColor(H->GetNumberField(TEXT("x")), H->GetNumberField(TEXT("y")), H->GetNumberField(TEXT("w")), H->GetNumberField(TEXT("h")));
			for (const FJVal& V : H->GetArrayField(TEXT("t"))) { UTexture2D* T = Cast<UTexture2D>(FDGData::Asset(TEXT("/Game/Bacchus/Art/Character/Fam/Mouth/") + V->AsString())); X.Tex.Add(T); MouthKeep.Add(T); }
			for (const FJVal& V : H->GetArrayField(TEXT("o"))) X.Off.Add(V->AsNumber()); for (const FJVal& V : H->GetArrayField(TEXT("v"))) X.Var.Add(V->AsNumber());
		}
	}
	Players[0]->OnEndReached.AddDynamic(this, &ADGFemme::Ended0);
	Players[1]->OnEndReached.AddDynamic(this, &ADGFemme::Ended1);
	Standby();
}

/** Phones: a film's clock starts when it is opened, but its picture is only swapped in two game pictures later. At 10 pictures a second that used up the
 *  third of a second "Suggest Yes" lasts, so only one of her two poses was seen (issue #8; pausing at the first picture is too late on a Mali-G57).
 *  1: open it stopped (the engine still delivers the first picture) and start it once shown. 2: play, rewind, then show. 0: as on the Mac. */
static TAutoConsoleVariable<int32> CVarFilm(TEXT("DG.PhoneFilm"), PLATFORM_ANDROID ? 1 : 0, TEXT("How Femme's short films start: 0 at once, 1 stopped until shown, 2 rewound before shown"));

/** How long 1 waits for the first picture: a Mali-G57 needs .5 to .75 s to decode it, and giving up too early starts the film unseen. */
static TAutoConsoleVariable<float> CVarFilmWait(TEXT("DG.PhoneFilmWait"), 2.2f, TEXT("Seconds DG.PhoneFilm 1 waits for a stopped film's first picture"));
static int32 NoStill = 0; // films in a row without a picture while stopped: after two of them this phone gets the old way

/** Every movie gets a texture of its own: a used one still holds the picture (and the size) of the movie before. */
void ADGFemme::NewTexture(int32 I)
{
	if (Textures[I]) Textures[I]->SetMediaPlayer(nullptr);
	UMediaTexture* T = NewObject<UMediaTexture>(this); T->AutoClear = false; T->NewStyleOutput = true; T->SetMediaPlayer(Players[I]); T->UpdateResource(); Textures[I] = T;
}
void ADGFemme::Open(const FString& Rel0, bool bLoop)
{
	// looping movies also exist several times over in one file: the Mac's player stutters whenever it jumps back
	FString Rel = Rel0; if (bLoop && FPaths::FileExists(FDGAssets::MoviesDir() / TEXT("Fam") / Rel + TEXT("_LOOP.mp4"))) Rel += TEXT("_LOOP");
	const int32 Back = 1 - Front;
	const FString File = FPaths::ConvertRelativePathToFull(FDGAssets::MoviesDir() / TEXT("Fam") / Rel + TEXT(".mp4"));
	Players[Back]->Close(); NewTexture(Back); Ready = 0; LetGo = 0; StartIn = 0; bBackEnded = false; Asked = FPlatformTime::Seconds();
	Wait = bLoop ? 0 : CVarFilm.GetValueOnGameThread(); if (Wait == 1 && NoStill >= 2) Wait = 0; Players[Back]->PlayOnOpen = Wait != 1;
	if (!Players[Back]->OpenFile(File)) { UE_LOG(LogTemp, Error, TEXT("DG: cannot open movie %s"), *File); static int32 N = 0; if (N++ < 5) DGCrumb(TEXT("film: cannot open ") + Rel); return; }
	Players[Back]->SetLooping(bLoop); Current = FName(*FPaths::GetBaseFilename(Rel0)); SlotMovie[Back] = Current; NextMove = bStandby ? StandMove : FDGFemMove();
	bLooping = bLoop; bPending = true; bEnded = false;
	DGCrumb(FString::Printf(TEXT("film: open %s slot %d loop %d wait %d"), *Current.ToString(), Back, bLoop ? 1 : 0, Wait));
}

void ADGFemme::Play(FName Movie, bool bLoop, float Hold) { bStandby = false; HoldNext = Hold; HoldT = 0; Open(Movie.ToString(), bLoop); }

void ADGFemme::Standby()
{
	bStandby = true; HoldNext = HoldT = 0;
	if (StandbyMovies.Num()) Open(StandbyMovies[FMath::RandRange(0, StandbyMovies.Num() - 1)], true);
}

void ADGFemme::SetMove(const TArray<double>& Off, const TArray<double>& Slide, const TArray<double>& Near)
{
	NextMove = FDGFemMove(); if (Off.Num() > 2) NextMove.Off = FVector(Off[0], Off[1], Off[2]); if (Slide.Num() > 2) { NextMove.From = Slide[0]; NextMove.To = Slide[1]; NextMove.Sec = Slide[2]; }
	if (Near.Num() > 5) { NextMove.NearAt = Near[0]; NextMove.NearScale = Near[1]; NextMove.NearOff = FVector(Near[2], Near[3], Near[4]); NextMove.NearBy = Near[5]; }
	if (bLooping) StandMove = NextMove;
}
void ADGFemme::MouthTick()
{
	// opens a little at 15 % and wide at 50 % of the line's loudest moment, closes under 10 % and 40 %, and keeps a shape for two frames at least
	const double T = FPlatformTime::Seconds();
	if (T - MouthT >= .0833) { const int32 W = Mouth == 2 ? (Loud < .1f ? 0 : Loud >= .4f ? 2 : 1) : Mouth == 1 ? (Loud >= .5f ? 2 : Loud >= .1f ? 1 : 0) : Loud >= .5f ? 2 : Loud >= .15f ? 1 : 0; if (W != Mouth) { Mouth = W; MouthT = T; static const bool bLog = FParse::Param(FCommandLine::Get(), TEXT("DGMouth")); if (bLog) UE_LOG(LogTemp, Display, TEXT("DG: mouth %d at loudness %.2f, %s %s"), W, Loud, *Shown.ToString(), Clips.Contains(Shown) ? TEXT("has a mouth") : TEXT("has none")); } }
	const FDGMouthClip* C = Mouth ? Clips.Find(Shown) : nullptr; if (!Mat) return;
	if (!C)
	{
		if (bMouthOn || LastMouthState != Mouth || LastMouthMovie != Shown) Mat->SetScalarParameterValue(TEXT("MouthOn"), 0);
		bMouthOn = false; LastMouthState = Mouth; LastMouthMovie = Shown; LastMouthFrame = INDEX_NONE; return;
	}
	const FDGMouthShape& S = C->S[Mouth - 1]; const int32 F = FMath::Clamp(FMath::FloorToInt32(Players[Front]->GetTime().GetTotalSeconds() * C->Rate) % FMath::Max(1, C->N), 0, C->N - 1);
	if (bMouthOn && LastMouthState == Mouth && LastMouthMovie == Shown && LastMouthFrame == F) return;
	const int32 V = S.Var.IsValidIndex(F) ? S.Var[F] : 0; UTexture2D* X = S.Tex.IsValidIndex(V) ? S.Tex[V].Get() : nullptr;
	if (!X)
	{
		if (bMouthOn) Mat->SetScalarParameterValue(TEXT("MouthOn"), 0);
		bMouthOn = false; LastMouthState = Mouth; LastMouthMovie = Shown; LastMouthFrame = F; return;
	}
	FLinearColor R = S.Rect; if (S.Off.IsValidIndex(F)) R.G += S.Off[F];
	Mat->SetTextureParameterValue(TEXT("MouthTex"), X); Mat->SetVectorParameterValue(TEXT("MouthRect"), R); Mat->SetScalarParameterValue(TEXT("MouthOn"), 1);
	bMouthOn = true; LastMouthState = Mouth; LastMouthMovie = Shown; LastMouthFrame = F;
}
void ADGFemme::Pose()
{
	FVector P = Home + Move.Off; float S = 1; if (Move.Sec > 0) P.X += FMath::Lerp(Move.From, Move.To, FMath::Fmod(MoveT, Move.Sec) / Move.Sec);
	if (Move.NearAt >= 0 && MoveT >= Move.NearAt)
	{
		P += Move.NearOff; S = Move.NearScale;
		// in front of everything on the counter: nearer to the camera and smaller by as much, so that she looks the same
		if (const APlayerController* PC = GetWorld()->GetFirstPlayerController(); PC && PC->PlayerCameraManager) { P = FMath::Lerp(P, PC->PlayerCameraManager->GetCameraLocation(), Move.NearBy); S *= 1 - Move.NearBy; }
	}
	const FVector TargetScale = FVector(2.816f, 1.584f, 1.f) * S;
	// Avoid enqueueing redundant component transform updates while the pose is stationary.
	if (!GetActorLocation().Equals(P, KINDA_SMALL_NUMBER)) SetActorLocation(P);
	if (!Plane->GetRelativeScale3D().Equals(TargetScale, KINDA_SMALL_NUMBER)) Plane->SetRelativeScale3D(TargetScale);
}

/** At the end the Mac's player jumps back to the first picture, so the texture lets go of it first and keeps the last one. */
void ADGFemme::Ended(int32 I)
{
	if (bPending && I != Front) { if (!bLooping) { bBackEnded = true; if (Ready) Textures[I]->SetMediaPlayer(nullptr); } return; }
	if (I != Front || bEnded || bPending || bLooping) return;
	bEnded = true; if (PLATFORM_ANDROID) LetGo = .25f; /* the phone's decoder delivers the last picture after the clock has ended, and does not jump back */ else Textures[Front]->SetMediaPlayer(nullptr);
	OnMovieEnded.Broadcast(Current);
}

void ADGFemme::Tick(float Dt)
{
	Super::Tick(Dt);
	for (int32 I = 0; I < 2; ++I)
	{
		const uint8 State = !Players[I] ? 0 : Players[I]->IsPlaying() ? 1 : Players[I]->IsPaused() ? 2 : Players[I]->IsPreparing() ? 3 : Players[I]->IsReady() ? 4 : 5;
		if (State != LastPlayerState[I])
		{
			static const TCHAR* Names[] = { TEXT("missing"), TEXT("playing"), TEXT("paused"), TEXT("preparing"), TEXT("ready"), TEXT("closed") };
			DGCrumb(FString::Printf(TEXT("film: slot %d movie %s state %s"), I, *SlotMovie[I].ToString(), Names[State]));
			LastPlayerState[I] = State;
		}
	}
	const bool bHidden = IsHidden();
	// Count MediaPlayer states over a coarse window: this shows whether both decoder
	// slots overlap, including while Femme is hidden, without changing playback.
	static double MediaProfileAt = FPlatformTime::Seconds();
	static uint64 MediaSamples = 0, MediaPlayingSlots = 0, MediaPreparingSlots = 0, MediaPausedSlots = 0, MediaReadySlots = 0, MediaHiddenTicks = 0, MediaPendingTicks = 0, MediaLoopTicks = 0;
	++MediaSamples; MediaHiddenTicks += bHidden ? 1 : 0; MediaPendingTicks += bPending ? 1 : 0; MediaLoopTicks += bLooping ? 1 : 0;
	for (int32 I = 0; I < 2; ++I)
	{
		MediaPlayingSlots += LastPlayerState[I] == 1 ? 1 : 0;
		MediaPausedSlots += LastPlayerState[I] == 2 ? 1 : 0;
		MediaPreparingSlots += LastPlayerState[I] == 3 ? 1 : 0;
		MediaReadySlots += LastPlayerState[I] == 4 ? 1 : 0;
	}
	const double MediaNow = FPlatformTime::Seconds();
	if (MediaNow - MediaProfileAt >= 10.)
	{
		const double N = FMath::Max<double>(MediaSamples, 1.);
		DGCrumb(FString::Printf(TEXT("media-tick: avg slots playing %.2f preparing %.2f paused %.2f ready %.2f; hidden %.1f%% pending %.1f%% looping %.1f%%; samples %llu window %.1f s"),
			MediaPlayingSlots / N, MediaPreparingSlots / N, MediaPausedSlots / N, MediaReadySlots / N,
			100. * MediaHiddenTicks / N, 100. * MediaPendingTicks / N, 100. * MediaLoopTicks / N,
			(unsigned long long)MediaSamples, MediaNow - MediaProfileAt));
		MediaProfileAt = MediaNow; MediaSamples = MediaPlayingSlots = MediaPreparingSlots = MediaPausedSlots = MediaReadySlots = MediaHiddenTicks = MediaPendingTicks = MediaLoopTicks = 0;
	}
	if (!bVisibilityLogged || bHidden != bWasHidden)
	{
		auto State = [](UMediaPlayer* P) -> const TCHAR*
		{
			return !P ? TEXT("missing") : P->IsPlaying() ? TEXT("playing") : P->IsPaused() ? TEXT("paused") : P->IsPreparing() ? TEXT("preparing") : P->IsReady() ? TEXT("ready") : TEXT("closed");
		};
		DGCrumb(FString::Printf(TEXT("film: visibility %s current %s shown %s pending %d front %d [%s] back %d [%s]"),
			bHidden ? TEXT("hidden") : TEXT("visible"), *Current.ToString(), *Shown.ToString(), bPending ? 1 : 0,
			Front, State(Players[Front]), 1 - Front, State(Players[1 - Front])));
		bVisibilityLogged = true; bWasHidden = bHidden;
	}
	MoveT += Dt; Pose(); MouthTick();
	if (LetGo > 0 && (LetGo -= Dt) <= 0 && !bPending && bEnded) Textures[Front]->SetMediaPlayer(nullptr);
	if (!bPending && StartIn > 0) { if (--StartIn == 0) Players[Front]->Play(); return; }
	if (!bPending && HoldT > 0) { HoldT -= Dt; if (HoldT <= 0) Players[Front]->Play(); return; } // PlayFamAnim's HoldFirstFrame
	if (!bPending)
	{
		// a little before the end, so that the jump back can never be seen
		if (!bLooping && !bEnded) { const FTimespan D = Players[Front]->GetDuration(); if (D > FTimespan::Zero() && Players[Front]->GetTime() >= D - FTimespan::FromMilliseconds(Current.ToString().Contains(TEXT("PUKE")) ? 130 : 10) /* these films hold their last picture a quarter of a second longer, so that no earlier one stays on screen */) Ended(Front); }
		return;
	}
	const int32 Back = 1 - Front;
	// Swap only once the new movie really has a picture: a new texture has no size before that, and two frames later it has been drawn.
	if (Textures[Back]->GetWidth() > 2) ++Ready;
	const double Since = FPlatformTime::Seconds() - Asked;
	if (Wait == 1 && Ready == 1) NoStill = 0;
	if (Wait == 1 && !Ready && Since > CVarFilmWait.GetValueOnGameThread()) { Wait = 0; ++NoStill; Players[Back]->Play(); } // no picture while stopped: the old way
	if (Wait == 2 && Ready == 1) { Players[Back]->Pause(); Players[Back]->Seek(FTimespan::Zero()); bBackEnded = false; }
	if (Wait == 2 && Ready >= 2 && Since < .9 && (Players[Back]->GetTime() > FTimespan::FromMilliseconds(60) || Ready < 4)) return; // the rewound picture is not there yet
	if (Ready >= 2)
	{
		Front = Back; bPending = false; const bool bGoOn = Move.Sec > 0 && NextMove.Sec == Move.Sec; Move = NextMove; if (!bGoOn) MoveT = 0; Pose();
		Mat->SetTextureParameterValue(TEXT("Movie"), Textures[Front]); Shown = Current;
		const int32 Old = 1 - Front;
		const TCHAR* OldState = Players[Old]->IsPlaying() ? TEXT("playing") : Players[Old]->IsPaused() ? TEXT("paused") : Players[Old]->IsPreparing() ? TEXT("preparing") : Players[Old]->IsReady() ? TEXT("ready") : TEXT("closed");
		DGCrumb(FString::Printf(TEXT("film: %s shown after %.2f s, %dx%d; old slot %d state %s"), *Current.ToString(), Since, Textures[Front]->GetWidth(), Textures[Front]->GetHeight(), Old, OldState));
		if (HoldNext > 0) { HoldT = HoldNext; HoldNext = 0; Players[Front]->Pause(); }
		else if (Wait) { bBackEnded = false; StartIn = 2; } // closing the old film below holds a phone up for a tenth of a second: start after that, with the first picture on screen
		Textures[Old]->SetMediaPlayer(nullptr); Players[Old]->Close();
		if (bBackEnded) { bEnded = true; OnMovieEnded.Broadcast(Current); }
	}
	else if (FPlatformTime::Seconds() - Asked > 4)
	{
		UE_LOG(LogTemp, Warning, TEXT("DG: movie %s shows no picture"), *Current.ToString()); bPending = false; bEnded = true;
		// Keep every failed transition in the report: a match may begin after many earlier standby films.
		DGCrumb(FString::Printf(TEXT("film: %s shows no picture after 4 s (player %s, time %.2f s of %.2f, texture %dx%d)"), *Current.ToString(),
			Players[Back]->IsPlaying() ? TEXT("playing") : Players[Back]->IsPaused() ? TEXT("paused") : Players[Back]->IsPreparing() ? TEXT("preparing") : Players[Back]->IsReady() ? TEXT("ready") : TEXT("closed"),
			Players[Back]->GetTime().GetTotalSeconds(), Players[Back]->GetDuration().GetTotalSeconds(), Textures[Back]->GetWidth(), Textures[Back]->GetHeight()));
	}
}
