/* allow.c - the "Allow internet access" switch.
 *
 * The unit filters network connections (Windows Filtering Platform). When the user turns the
 * switch on, two rules are added that permit outgoing connections to a web server's secure port
 * (TCP 443) and name lookups (UDP 53), plus TCP to the proxy port when a proxy is set to another
 * port than 443; nothing incoming and nothing else. The unit's own rules are not touched. The rules
 * are gone after a restart of the unit; the choice is kept in <data>\allow-internet and the service
 * adds them again when it starts. Off by default. */
#include "util/util.h"
#include "platform/platform.h"
#include "net/net.h"
#include "net/proxy.h"
#include "store/store.h"

static int g_active, g_want;

static void marker(char *out, u32 cap) { st_fmt(out, cap, "%s\\allow-internet", g_st.data_dir); }

static int apply(int on)
{
  int r = pl_allow_out(on, on && proxy_on() ? proxy_port() : 0);
  pl_log("internet access %s: %s (%x)", on ? "allowed" : "no longer allowed", r ? "REFUSED by the unit" : "done", (u32)r);
  g_active = on && !r;
  return r;
}

void allow_init(void)
{
  char path[300];
  marker(path, sizeof path);
  if (pl_exists(path) && !apply(1)) g_want = 1;
}

/* the proxy port may have changed: take the rules back and add them again */
void allow_reload(void)
{
  if (!g_want) return;
  if (g_active) pl_allow_out(0, 0);
  apply(1);
}

int allow_active(void) { return g_active; }

/* 0, or why not */
const char *allow_set(int on)
{
  char path[300];
  marker(path, sizeof path);
  if (apply(on)) return on ? "The unit refused the permission. Nothing was changed." : "The permission could not be taken back now. It ends at the next restart.";
  g_want = on;
  if (on) { if (pl_write_all(path, "1", 1)) return "Allowed until the next restart; the choice could not be saved."; }
  else pl_delete(path);
  return 0;
}
