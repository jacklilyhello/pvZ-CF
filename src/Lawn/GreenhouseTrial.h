// SPDX-License-Identifier: LGPL-3.0-or-later
#pragma once

#include "PvzpLib/PvzpFoley.h"
#include "misc/KeyCodes.h"

#include <cstdint>
#include <string_view>

class Board;
class LawnApp;

namespace Sexy
{
	class Graphics;
	class Image;
}

class GreenhouseTrial
{
	enum class Result { InProgress, Cleared, Breached };

	Sexy::Image* mField = nullptr;
	Sexy::Image* mTower = nullptr;
	Sexy::Image* mSalvager = nullptr;
	Sexy::Image* mPulse = nullptr;
	Sexy::Image* mLogo = nullptr;
	Sexy::Image* mFont = nullptr;
	intptr_t mPlantSound = -1;
	intptr_t mShootSound = -1;
	intptr_t mHitSound = -1;
	Result mResult = Result::InProgress;
	int mColumn = 2;
	int mRow = 2;
	int mImpactTicks = 0;
	int mImpactX = 0;
	int mImpactY = 0;
	int mChargeNoticeTicks = 0;

	void DrawText(Sexy::Graphics& graphics, int x, int y, std::string_view text) const;
	void PlaceTower(Board& board, int column, int row);

public:
	bool Load(LawnApp& app);
	void Reset(Board& board);
	void Update(Board& board);
	void Draw(Board& board, Sexy::Graphics& graphics) const;
	void Click(Board& board, int x, int y);
	void KeyDown(Board& board, Sexy::KeyCode key);
	int SpawnRow(int wave) const;
	void PlayFoley(LawnApp& app, FoleyType type) const;
	void Breach(Board& board);
	void Impact(Board& board, int x, int y, int row, int damage);
	static void Report(const char* event, int tick = 0, int column = -1,
		int row = -1, int value = 0, const char* message = "");
};
