#include "xProtocol.h"

String Protocol::buf;
long Protocol::currentSeq = -1;
bool Protocol::hasCurrentSeq = false;
uint32_t Protocol::i2cErrors = 0;
bool Protocol::wireInitialized = false;
Print *Protocol::replyTarget = &SERIAL_IO;
