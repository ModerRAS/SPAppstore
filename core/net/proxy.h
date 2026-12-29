/* proxy.h - the optional HTTP proxy for HTTPS connections (proxy.c).
 *
 * Only a plain HTTP proxy: https:// goes through CONNECT, there is no login and no
 * SOCKS. Local addresses never use it. The setting is kept in <data>\proxy. */
#pragma once
#include "util/util.h"

typedef struct {
  int on;
  char host[128];
  u16 port;
  u32 gen;                                              /* a new one after every proxy_set that took effect */
} proxy_snap;

void proxy_load(void);                                  /* from <data>\proxy, before allow_init */
void proxy_snapshot(proxy_snap *s);                     /* the whole setting at once, for the network thread */
int proxy_on(void);
u16 proxy_port(void);
int proxy_address(char *host, u32 cap, u16 *port);      /* 1 when there is an address */
u32 proxy_generation(void);
const char *proxy_set(int on, const char *host, u32 port);    /* 0, or why not; all or nothing */
