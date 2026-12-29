// Battery profile chosen by the user (settings "chem", "cells", "mah").
#ifndef SENTRY_APP_BATTERY_PROFILE_H
#define SENTRY_APP_BATTERY_PROFILE_H

#include "xSettings.h"

static inline int battChemistry() { return PDB_CHEM_LIION + g_settings.getInt(SET_CHEM); }
static inline int battCells() { return g_settings.getInt(SET_CELLS); } // 0 = no battery
static inline float battCapacityMah() { return g_settings.get(SET_MAH); } // 0 = voltage only

#endif // SENTRY_APP_BATTERY_PROFILE_H
