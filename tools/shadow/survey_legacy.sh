#!/bin/bash
# Read-only survey of the live legacy BBMS server, for planning the shadow site (spec 08 §8.3, layers 3 and 4).
#
#   sudo bash survey_legacy.sh > survey.txt      # on the live server; then read survey.txt and share it
#
# It CHANGES NOTHING: no installs, no config edits, no restarts, no writes to the database (MySQL is only queried).
# It prints NO SECRETS: the .env file's values are never printed (only the names of its settings and the database's
# host, port and name), and every line of output passes through `redact`, which masks anything that looks like a
# password, token or key. Read the output before sharing it anyway.
#
# Needs root for the nginx config, the crontabs and MySQL's root login over its local socket. Takes a few seconds.
set -u
APP=${BBMS_APP:-/home/forge/bbms.buildbrighton.com/current}

# Mask secrets: key=value / key: value pairs whose key names a secret, URLs with a password, and long random strings.
redact() {
  sed -E \
    -e 's/((pass(word)?|passwd|secret|token|api[_-]?key|private[_-]?key|auth|credential|dsn)[A-Za-z_]*["'"'"']?[[:space:]]*[=:][[:space:]]*["'"'"']?)[^"'"'"'[:space:]]+/\1<redacted>/Ig' \
    -e 's#(://[^/:@[:space:]]+:)[^@[:space:]]+@#\1<redacted>@#g' \
    -e 's#(amazonaws\.com/)[0-9]+#\1<account>#g' \
    -e 's/[A-Za-z0-9+_-]{32,}={0,2}/<redacted-long-string>/g'
}
section() { printf '\n==== %s ====\n' "$1"; }
run() { "$@" 2>&1 | redact; }

{
section "System"
. /etc/os-release 2>/dev/null && echo "OS: $PRETTY_NAME"
echo "Kernel: $(uname -r)"; echo "Uptime: $(uptime)"
timedatectl 2>/dev/null | grep -E 'Time zone|synchronized|NTP' || date
run df -h / /var /home
run free -m

section "Listening ports (what serves what)"
run ss -ltnp

section "Running services"
systemctl list-units --type=service --state=running --no-legend --no-pager 2>/dev/null | awk '{print $1}'

section "nginx"
run nginx -v
echo "(the mirror module is built in from nginx 1.13.4)"
echo "-- enabled sites: $(ls /etc/nginx/sites-enabled 2>/dev/null | tr '\n' ' ')"
echo "-- server blocks and routing (directives only):"
nginx -T 2>/dev/null | grep -E '^# configuration file|^\s*(server_name|listen|location|root|fastcgi_pass|proxy_pass|mirror|access_log|error_log|client_max_body_size|ssl_certificate|return|rewrite|include) ' | grep -v -E 'ssl_certificate_key' | redact

section "Device traffic in nginx's access logs (for sizing the mirror)"
for log in /var/log/nginx/*access*.log; do
  [ -f "$log" ] || continue
  echo "$log: $(wc -l < "$log") lines; /acs requests: $(grep -c ' /acs' "$log"); since $(head -1 "$log" | grep -o '\[[^]]*\]' | head -1)"
  echo "  by path (first two parts):"
  grep -o '"[A-Z]* /acs[^ ?]*' "$log" | awk '{print $2}' | cut -d/ -f1-3 | sort | uniq -c | sort -rn | head -8 | redact
done

section "PHP and the Laravel app"
run php -v | head -1
ls -d /etc/php/*/fpm 2>/dev/null
echo "App: $APP -> $(readlink -f "$APP" 2>/dev/null)"
ls -1 "$(dirname "$APP")/releases" 2>/dev/null | tail -3 | sed 's/^/  release /'
[ -f "$APP/artisan" ] && (cd "$APP" && php artisan --version 2>&1 | head -1 | redact)
if [ -f "$APP/.env" ]; then
  echo "-- .env setting names (values not shown):"
  grep -E '^[A-Z_]+=' "$APP/.env" | cut -d= -f1 | tr '\n' ' '; echo
  echo "-- database location: $(grep -E '^DB_(CONNECTION|HOST|PORT|DATABASE)=' "$APP/.env" | tr '\n' ' ')"
  echo "-- drivers: $(grep -E '^(QUEUE|MAIL|CACHE|SESSION|BROADCAST)_DRIVER=' "$APP/.env" | tr '\n' ' ')"
fi
du -sh "$APP/storage/logs" 2>/dev/null
ls -la "$APP/storage/logs" 2>/dev/null | tail -5

section "MySQL"
run mysql --version
grep -rhE '^\s*(bind-address|port|log_bin|server-id|max_allowed_packet|innodb_buffer_pool_size)\b' /etc/mysql 2>/dev/null | redact
# Log in as MySQL's root over the local socket; if that's refused, with the app's own login from .env (never printed).
MYSQL=(mysql --no-defaults -NB)
if ! mysql -NB -e 'SELECT 1' >/dev/null 2>&1; then
  if [ -f "$APP/.env" ]; then
    DBU=$(grep -E '^DB_USERNAME=' "$APP/.env" | cut -d= -f2- | tr -d '"'"'")
    export MYSQL_PWD=$(grep -E '^DB_PASSWORD=' "$APP/.env" | cut -d= -f2- | tr -d '"'"'")
    DBH=$(grep -E '^DB_HOST=' "$APP/.env" | cut -d= -f2-); DBP=$(grep -E '^DB_PORT=' "$APP/.env" | cut -d= -f2-)
    MYSQL=(mysql --no-defaults -NB -u "$DBU" -h "${DBH:-127.0.0.1}" -P "${DBP:-3306}")
    echo "(MySQL root login refused; using the app's login)"
  fi
else
  MYSQL=(mysql -NB)
fi
q() { "${MYSQL[@]}" -e "$1" 2>&1 | redact; }
echo "-- server: $(q 'SELECT VERSION()')"
echo "-- databases (MB):"
q "SELECT table_schema, ROUND(SUM(data_length+index_length)/1048576,1), COUNT(*) FROM information_schema.tables
   WHERE table_schema NOT IN ('mysql','sys','performance_schema','information_schema') GROUP BY table_schema"
DB=$(grep -E '^DB_DATABASE=' "$APP/.env" 2>/dev/null | cut -d= -f2-)
if [ -n "$DB" ]; then
  echo "-- door and machine decisions logged by the app (access_log), last 7 days: count, first, last:"
  q "SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM \`$DB\`.access_log WHERE created_at > NOW() - INTERVAL 7 DAY"
  echo "-- by device, last 7 days:"
  q "SELECT service, COUNT(*) FROM \`$DB\`.access_log WHERE created_at > NOW() - INTERVAL 7 DAY GROUP BY service ORDER BY 2 DESC LIMIT 10"
  echo "-- largest tables in $DB (MB, approx rows):"
  q "SELECT table_name, ROUND((data_length+index_length)/1048576,1), table_rows, engine FROM information_schema.tables
     WHERE table_schema='$DB' ORDER BY data_length+index_length DESC LIMIT 15"
fi
echo "-- MySQL accounts (user@host only, no passwords):"
q "SELECT CONCAT(user,'@',host) FROM mysql.user ORDER BY user"
echo "-- binary logging: $(q "SHOW VARIABLES LIKE 'log_bin'" | tr '\t' ' ')"
echo "-- connections now: $(q "SHOW STATUS LIKE 'Threads_connected'" | tr '\t' ' ')"
unset MYSQL_PWD

section "Scheduled jobs (secrets masked)"
echo "-- /etc/crontab:"; grep -v -E '^\s*(#|$)' /etc/crontab 2>/dev/null | redact
for f in /etc/cron.d/*; do [ -f "$f" ] && { echo "-- $f:"; grep -v -E '^\s*(#|$)' "$f" | redact; }; done
for u in $(cut -d: -f1 /etc/passwd); do
  out=$(crontab -l -u "$u" 2>/dev/null | grep -v -E '^\s*(#|$)')
  [ -n "$out" ] && { echo "-- crontab for $u:"; echo "$out" | redact; }
done
echo "-- supervisor programs:"; grep -h -E '^\[program:|^command=' /etc/supervisor/conf.d/*.conf 2>/dev/null | redact

section "Backups"
ls -la /var/backups 2>/dev/null | grep -i -E 'sql|dump|bbms' | head
grep -rl -E 'mysqldump|xtrabackup|backup' /etc/cron* /var/spool/cron 2>/dev/null | head
find / -xdev \( -name '*.sql' -o -name '*.sql.gz' \) -size +1M -mtime -30 2>/dev/null | head -10 | while read -r f; do
  echo "$f $(du -h "$f" | cut -f1) $(date -r "$f" +%F)"; done

section "Mail"
systemctl is-active postfix exim4 sendmail 2>/dev/null | paste -sd' '

section "Private network"
ip -4 addr | grep -E 'inet ' | grep -v 127.0.0.1
} 2>&1
