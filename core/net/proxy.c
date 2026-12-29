/* proxy.c - the optional HTTP proxy for HTTPS connections.
 *
 * Just a host and a port of a plain HTTP proxy: HTTPS goes through CONNECT, no login,
 * no SOCKS. The setting is kept in <data>\proxy: a first line 1 or 0 (on or off) and a
 * second line host:port. The address is kept while the proxy is off, so the screen can
 * show it again. A file with only host:port is the older form and means on. A missing
 * file means off and no address. Off by default. The API thread does not close the
 * network thread's connection: http.c watches the generation and drops it itself. */
#include "util/util.h"
#include "platform/platform.h"
#include "net/net.h"
#include "net/proxy.h"
#include "store/store.h"

static int g_on;
static char g_host[128];
static u16 g_port;
static u32 g_gen;

static void marker(char *out, u32 cap) { st_fmt(out, cap, "%s\\proxy", g_st.data_dir); }

/* IPv4 address or host name: letters, digits, dot, dash, underscore */
static int host_ok(const char *h)
{
  u32 i;
  if (!h || !h[0] || st_len(h) >= 128) return 0;
  for (i = 0; h[i]; i++) {
    char c = h[i];
    if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) continue;
    if (c == '.' || c == '-' || c == '_') continue;
    return 0;
  }
  return 1;
}

void proxy_snapshot(proxy_snap *s)
{
  pl_lock();
  s->on = g_on;
  st_copy(s->host, sizeof s->host, g_host);
  s->port = g_port;
  s->gen = g_gen;
  pl_unlock();
}

int proxy_on(void) { proxy_snap s; proxy_snapshot(&s); return s.on; }
u16 proxy_port(void) { proxy_snap s; proxy_snapshot(&s); return s.port; }
int proxy_address(char *host, u32 cap, u16 *port)
{
  proxy_snap s;
  proxy_snapshot(&s);
  if (host && cap) st_copy(host, cap, s.host);
  if (port) *port = s.port;
  return s.host[0] != 0;
}
u32 proxy_generation(void) { proxy_snap s; proxy_snapshot(&s); return s.gen; }

void proxy_load(void)
{
  char path[300], *t, *p;
  u32 n = 0, i, port = 0;
  int on;
  char host[128];
  pl_lock();
  g_on = 0; g_host[0] = 0; g_port = 0;
  pl_unlock();
  marker(path, sizeof path);
  t = pl_read_all(path, &n, 200);
  if (!t) return;
  p = t;
  if ((t[0] == '0' || t[0] == '1') && (t[1] == '\n' || t[1] == '\r' || t[1] == 0)) {
    on = t[0] == '1';
    p = t + 1;
    while (*p == '\r' || *p == '\n') p++;
  } else on = 1;                                     /* an older file is just host:port */
  for (i = st_len(p); i && (p[i - 1] == '\r' || p[i - 1] == '\n' || p[i - 1] == ' ' || p[i - 1] == '\t'); i--) p[i - 1] = 0;
  if (!p[0]) {
    pl_log("proxy: %s, no address", on ? "on" : "off");
    pl_free(t);
    return;
  }
  for (i = st_len(p); i > 0 && p[i - 1] != ':'; i--) {}
  if (i > 0 && st_parse_u32(p + i, &port) && port >= 1 && port <= 65535) {
    p[i - 1] = 0;
    st_copy(host, sizeof host, p);
    if (host_ok(host)) {
      pl_lock();
      g_on = on;
      st_copy(g_host, sizeof g_host, host);
      g_port = (u16)port;
      pl_unlock();
      pl_log("proxy: %s %s:%u", on ? "on" : "off", host, port);
      pl_free(t);
      return;
    }
  }
  pl_log("proxy: the saved setting could not be read, the proxy is off");
  pl_free(t);
}

/* 0, or why not: nothing is changed unless it is saved first */
const char *proxy_set(int on, const char *host, u32 port)
{
  char path[300], line[180], nh[128];
  u16 np = 0;
  int n_on = on ? 1 : 0;
  if (host && host[0]) {
    if (!host_ok(host)) return "The proxy address is not valid.";
    if (port < 1 || port > 65535) return "The proxy port is not valid.";
    st_copy(nh, sizeof nh, host);
    np = (u16)port;
  } else {
    if (n_on) return "Set a proxy address first.";
    pl_lock();
    st_copy(nh, sizeof nh, g_host);
    np = g_port;
    pl_unlock();
  }
  marker(path, sizeof path);
  if (nh[0]) st_fmt(line, sizeof line, "%d\n%s:%u", n_on, nh, (u32)np);
  else st_fmt(line, sizeof line, "%d\n", n_on);
  if (pl_write_all(path, line, st_len(line))) return "The proxy setting could not be saved.";
  pl_lock();
  g_on = n_on;
  st_copy(g_host, sizeof g_host, nh);
  g_port = np;
  g_gen++;
  pl_unlock();
  pl_log("proxy %s: %s:%u", n_on ? "on" : "off", nh, (u32)np);
  allow_reload();
  return 0;
}
