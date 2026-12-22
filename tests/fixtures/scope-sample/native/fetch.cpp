#include <curl/curl.h>
#include "fetch.h"

int fetch() { return curl_global_init(CURL_GLOBAL_DEFAULT); }
