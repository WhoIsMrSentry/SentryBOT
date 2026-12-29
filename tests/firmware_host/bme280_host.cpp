// Worked example of the Bosch BMP280 datasheet (section 3.12) for peripherals/xBme280Math.h.
#include <math.h>
#include <stdio.h>
#include "peripherals/xBme280Math.h"

int main() {
  Bme280Cal c;
  c.t1 = 27504; c.t2 = 26435; c.t3 = -1000;
  c.p1 = 36477; c.p2 = -10685; c.p3 = 3024; c.p4 = 2855; c.p5 = 140; c.p6 = -7; c.p7 = 15500; c.p8 = -14600; c.p9 = 6000;
  const double fine = c.fine(519888);
  const float t = Bme280Cal::celsius(fine), p = c.hPa(415148, fine);
  // typical humidity trimming values of a real chip
  c.h1 = 75; c.h2 = 362; c.h3 = 0; c.h4 = 315; c.h5 = 50; c.h6 = 30;
  const float dry = c.percent(22000, fine), wet = c.percent(34000, fine);
  printf("%.2f C, %.2f hPa, %.1f %%, %.1f %%\n", (double)t, (double)p, (double)dry, (double)wet);
  const bool ok = fabsf(t - 25.08f) < 0.01f && fabsf(p - 1006.53f) < 0.05f && dry >= 0 && dry < wet && wet <= 100;
  return ok ? 0 : 1;
}
