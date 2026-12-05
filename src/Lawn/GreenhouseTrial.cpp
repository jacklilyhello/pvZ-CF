// SPDX-License-Identifier: LGPL-3.0-or-later
#include "GreenhouseTrial.h"

#include "Board.h"
#include "GameConstants.h"
#include "LawnApp.h"
#include "SeedPacket.h"
#include "graphics/Graphics.h"
#include "graphics/Image.h"
#include "misc/ResourceManager.h"

#include <algorithm>
#include <array>
#include <cstdio>
#include <format>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

namespace
{
constexpr int PlantCost = 60;
constexpr int FirstPlantableRow = 1;
constexpr int LastPlantableRow = 3;
constexpr int PlantableColumns = 6;
constexpr int ColumnWidth = 80;
constexpr int RowHeight = 100;
constexpr int FirstWaveDelay = 130;
constexpr int InterWaveDelay = 630;
constexpr std::array WaveRows{2, 1, 3, 2, 3, 1};
constexpr int FontCellWidth = 12;
constexpr int FontCellHeight = 16;
constexpr int FontColumns = 16;
constexpr int FontAdvance = 10;
constexpr int SpriteFrames = 4;
const Sexy::Rect RestartButton{558, 122, 197, 28};
}

bool GreenhouseTrial::Load(LawnApp& app)
{
	auto& resources = *app.mResourceManager;
	if (!resources.ParseResourcesFile("demo/resources.xml") || !resources.LoadResources("Trial"))
	{
		const auto error = resources.GetErrorText();
		Report("error", 0, -1, -1, 0, error.c_str());
		return false;
	}

	mField = resources.GetImage("TRIAL_FIELD");
	mTower = resources.GetImage("TRIAL_TOWER");
	mSalvager = resources.GetImage("TRIAL_SALVAGER");
	mPulse = resources.GetImage("TRIAL_PULSE");
	mLogo = resources.GetImage("TRIAL_LOGO");
	mFont = resources.GetImage("TRIAL_FONT");
	mPlantSound = resources.GetSound("TRIAL_PLANT");
	mShootSound = resources.GetSound("TRIAL_SHOOT");
	mHitSound = resources.GetSound("TRIAL_HIT");
	const bool loaded = mField && mTower && mSalvager && mPulse && mLogo && mFont &&
		mPlantSound >= 0 && mShootSound >= 0 && mHitSound >= 0;
	if (!loaded)
		Report("error", 0, -1, -1, 0, "The Trial group is missing a required resource ID.");
	return loaded;
}

void GreenhouseTrial::Reset(Board& board)
{
	board.mPlants.DataArrayFreeAll();
	board.mZombies.DataArrayFreeAll();
	board.mProjectiles.DataArrayFreeAll();
	board.mMainCounter = 0;
	board.mBoardUpdateCounter = 0;
	board.mLevel = 1;
	board.mSunMoney = 420;
	board.mCurrentWave = 0;
	board.mTotalSpawnedWaves = 0;
	board.mNumWaves = static_cast<int>(WaveRows.size());
	board.mZombieCountDown = FirstWaveDelay;
	board.mZombieCountDownStart = FirstWaveDelay;
	board.mHugeWaveCountDown = 0;
	board.mRiseFromGraveCounter = 0;
	board.mFinalWaveSoundCounter = 0;
	board.mZombieHealthToNextWave = 0;
	board.mZombieHealthWaveStart = 0;
	board.mOutOfMoneyCounter = 0;
	board.mSeedBank->mNumPackets = 0;
	for (int row = 0; row < MAX_GRID_SIZE_Y; ++row)
	{
		board.mIceTimer[row] = 0;
		board.mPlantRow[row] = row >= FirstPlantableRow && row <= LastPlantableRow
			? PlantRowType::PLANTROW_NORMAL : PlantRowType::PLANTROW_DIRT;
	}
	for (int wave = 0; wave < board.mNumWaves; ++wave)
	{
		std::fill_n(board.mZombiesInWave[wave], MAX_ZOMBIES_IN_WAVE, ZombieType::ZOMBIE_INVALID);
		board.mZombiesInWave[wave][0] = ZombieType::ZOMBIE_NORMAL;
	}
	mResult = Result::InProgress;
	mImpactTicks = 0;
	mChargeNoticeTicks = 0;
	mColumn = 2;
	mRow = 2;
	Report("ready");
}

void GreenhouseTrial::Update(Board& board)
{
	if (mResult != Result::InProgress)
		return;

	++board.mMainCounter;
	++board.mBoardUpdateCounter;
	if (mImpactTicks > 0)
		--mImpactTicks;
	if (mChargeNoticeTicks > 0)
		--mChargeNoticeTicks;

	board.UpdateActors();
	if (mResult != Result::InProgress)
		return;
	if (board.mCurrentWave == 0 && board.mPlants.mSize == 0)
		return;

	const int wave = board.mCurrentWave;
	board.UpdateZombieSpawning();
	if (board.mCurrentWave != wave)
	{
		board.mZombieCountDown = InterWaveDelay;
		board.mZombieCountDownStart = InterWaveDelay;
		board.mRiseFromGraveCounter = 0;
	}
	else if (board.mCurrentWave == board.mNumWaves && !board.AreEnemyZombiesOnScreen())
	{
		mResult = Result::Cleared;
		Report("clear", board.mMainCounter);
	}
}

void GreenhouseTrial::DrawText(Sexy::Graphics& graphics, int x, int y, std::string_view text) const
{
	for (unsigned char character : text)
	{
		if (character >= 32 && character <= 126)
		{
			const int glyph = character - 32;
			graphics.DrawImage(mFont, x, y, Sexy::Rect((glyph % FontColumns) * FontCellWidth,
				(glyph / FontColumns) * FontCellHeight, FontCellWidth, FontCellHeight));
		}
		x += FontAdvance;
	}
}

void GreenhouseTrial::Draw(Board& board, Sexy::Graphics& graphics) const
{
	graphics.DrawImage(mField, 0, 0);
	graphics.DrawImage(mLogo, 42, 23);
	graphics.SetColor(Sexy::Color(19, 39, 43));
	graphics.FillRect(540, 22, 217, 138);
	graphics.SetColor(Sexy::Color(77, 147, 136));
	graphics.DrawRect(540, 22, 217, 138);
	DrawText(graphics, 556, 36, "RELAY 01");
	DrawText(graphics, 556, 62, std::format("CHARGE {:03}", board.mSunMoney));
	DrawText(graphics, 556, 88, std::format("WAVE {}/{}", board.mCurrentWave, board.mNumWaves));
	graphics.SetColor(Sexy::Color(38, 82, 77));
	graphics.FillRect(RestartButton);
	DrawText(graphics, 570, 128, "RESTART");

	graphics.SetColor(Sexy::Color(223, 207, 136, 225));
	graphics.DrawRect(board.GridToPixelX(mColumn, mRow) + 4,
		board.GridToPixelY(mColumn, mRow) + 4, ColumnWidth - 8, RowHeight - 8);

	for (const auto* plant : board.mPlants)
	{
		if (plant->mDead)
			continue;
		const int frame = plant->mFrame % SpriteFrames;
		graphics.DrawImageCel(mTower, plant->mX + 4, plant->mY + 9, frame);
		if (plant->mRecentlyEatenCountdown > 0)
		{
			graphics.SetColor(Sexy::Color(233, 132, 93));
			graphics.FillRect(plant->mX + 14, plant->mY + 90, plant->mPlantHealth / 6, 3);
		}
	}
	for (const auto* enemy : board.mZombies)
	{
		if (enemy->mDead)
			continue;
		const int frame = enemy->mFrame % SpriteFrames;
		graphics.DrawImageCel(mSalvager, enemy->mX + 12, enemy->mY + 34, frame);
		if (enemy->mJustGotShotCounter > 0)
		{
			graphics.SetColor(Sexy::Color(239, 177, 93));
			graphics.FillRect(enemy->mX + 31, enemy->mY + 32,
				56 * enemy->mBodyHealth / enemy->mBodyMaxHealth, 3);
		}
	}
	for (const auto* projectile : board.mProjectiles)
	{
		if (!projectile->mDead)
			graphics.DrawImage(mPulse, projectile->mX + 7, projectile->mY + 8);
	}
	if (mImpactTicks > 0)
	{
		graphics.SetColor(Sexy::Color(255, 218, 130));
		const int radius = (18 - mImpactTicks) / 2;
		graphics.DrawRect(mImpactX - radius, mImpactY - radius, radius * 2, radius * 2);
	}

	graphics.SetColor(Sexy::Color(19, 39, 43));
	graphics.FillRect(38, 500, 720, 72);
	graphics.SetColor(Sexy::Color(77, 147, 136));
	graphics.DrawRect(38, 500, 720, 72);
	if (mResult == Result::Cleared)
		DrawText(graphics, 52, 514, "RELAY SECURED. RESTART TO PLAY AGAIN.");
	else if (mResult == Result::Breached)
		DrawText(graphics, 52, 514, "RELAY BREACHED. RESTART TO TRY AGAIN.");
	else if (mChargeNoticeTicks > 0)
		DrawText(graphics, 52, 514, "NOT ENOUGH CHARGE FOR ANOTHER BLOOM.");
	else
		DrawText(graphics, 52, 514, "CLICK A BED TO PLACE A BLOOM. COST 60.");
	DrawText(graphics, 52, 540, "ARROWS MOVE FOCUS  /  ENTER PLANTS");
}

void GreenhouseTrial::PlaceTower(Board& board, int column, int row)
{
	if (mResult != Result::InProgress ||
		board.CanPlantAt(column, row, SeedType::SEED_PEASHOOTER) != PlantingReason::PLANTING_OK)
		return;
	if (board.mSunMoney < PlantCost)
	{
		mChargeNoticeTicks = 150;
		return;
	}
	if (board.TakeSunMoney(PlantCost))
	{
		board.AddPlant(column, row, SeedType::SEED_PEASHOOTER, SeedType::SEED_NONE);
		Report("plant", board.mMainCounter, column, row, board.mSunMoney);
	}
}

void GreenhouseTrial::Click(Board& board, int x, int y)
{
	if (RestartButton.Contains(x, y))
	{
		Reset(board);
		return;
	}
	if (x < LAWN_XMIN || x >= LAWN_XMIN + PlantableColumns * ColumnWidth ||
		y < LAWN_YMIN + FirstPlantableRow * RowHeight || y >= LAWN_YMIN + (LastPlantableRow + 1) * RowHeight)
		return;
	mColumn = board.PixelToGridX(x, y);
	mRow = board.PixelToGridY(x, y);
	PlaceTower(board, mColumn, mRow);
}

void GreenhouseTrial::KeyDown(Board& board, Sexy::KeyCode key)
{
	switch (key)
	{
	case Sexy::KEYCODE_LEFT: mColumn = std::max(0, mColumn - 1); break;
	case Sexy::KEYCODE_RIGHT: mColumn = std::min(PlantableColumns - 1, mColumn + 1); break;
	case Sexy::KEYCODE_UP: mRow = std::max(FirstPlantableRow, mRow - 1); break;
	case Sexy::KEYCODE_DOWN: mRow = std::min(LastPlantableRow, mRow + 1); break;
	case Sexy::KEYCODE_RETURN:
	case Sexy::KEYCODE_SPACE: PlaceTower(board, mColumn, mRow); break;
	default: break;
	}
}

int GreenhouseTrial::SpawnRow(int wave) const
{
	return WaveRows[wave];
}

void GreenhouseTrial::PlayFoley(LawnApp& app, FoleyType type) const
{
	switch (type)
	{
	case FoleyType::FOLEY_PLANT:
	case FoleyType::FOLEY_PLANT2: app.PlaySample(mPlantSound); break;
	case FoleyType::FOLEY_THROW: app.PlaySample(mShootSound); break;
	case FoleyType::FOLEY_SPLAT: app.PlaySample(mHitSound); break;
	default: break;
	}
}

void GreenhouseTrial::Breach(Board& board)
{
	mResult = Result::Breached;
	Report("breach", board.mMainCounter);
}

void GreenhouseTrial::Impact(Board& board, int x, int y, int row, int damage)
{
	mImpactX = x;
	mImpactY = y;
	mImpactTicks = 18;
	Report("hit", board.mMainCounter, -1, row, damage);
}

void GreenhouseTrial::Report(const char* event, int tick, int column, int row, int value, const char* message)
{
	std::printf("[trial] %s tick=%d column=%d row=%d value=%d %s\n", event, tick, column, row, value, message);
#ifdef __EMSCRIPTEN__
	EM_ASM({
		window.dispatchEvent(new CustomEvent('pvz-trial', {
			detail: { event: UTF8ToString($0), tick: $1, column: $2, row: $3, value: $4, message: UTF8ToString($5) }
		}));
	}, event, tick, column, row, value, message);
#endif
}
