# The test Moodle (for the staging site)

A real Moodle for rehearsing the Moodle integration (spec 06 §6.12) against the **staging** site: "Log in with BBMS"
and course-completion checks. It is **not** the space's live Moodle, which must never be pointed at staging.

- Address: https://moodle.165-232-43-142.sslip.io:8443 (sslip.io turns the name into the clone droplet's IP).
- Where: the clone droplet (BBMSUPDATE, 165.232.43.142; see `tools/clone_test/README.md` for access), next to the
  trustee demo on the same port (nginx picks the site by name).
- Moodle 4.5 LTS (`moodle-latest-405.tgz`), PHP 8.3 in `moodlehq/moodle-php-apache:8.3`, Postgres 16. Built 2026-12-20.
- Needs the droplet's DigitalOcean firewall ("Noaccess") to allow **outbound DNS (53) and HTTPS (443)**: Moodle calls
  staging's token and userinfo endpoints, and Docker pulls images directly.

## What's on the droplet

| Thing | Where |
|---|---|
| Code, config.php | `/root/moodle-test/code` (root-owned; `config.php` is www-data's, with `$CFG->sslproxy = true`) |
| Data | `/root/moodle-test/data` → `/var/www/moodledata` |
| Passwords (db, Moodle `admin`) | `/root/moodle-test/env` (root only; never print) |
| Web-service token | `/root/moodle-test/data/bbms-token` (also `MOODLE_TOKEN` in staging's secrets) |
| Containers | `moodle-web` (Apache on 127.0.0.1:8090, host network), `moodle-db` (Postgres on 127.0.0.1:5435, volume `moodle-test-pgdata`) |
| nginx | `/etc/nginx/sites-available/moodle-test`, cert in `/etc/nginx/moodle-test/` |
| Cron | `/etc/cron.d/moodle-test` (every minute; course completion is worked out by Moodle's cron) |
| Docker | `/etc/systemd/system/docker.service.d/no-proxy.conf` drops the old tunnel proxy, as outbound is open |

## What's set up in Moodle

`setup_bbms.php` (run as www-data: copy it into the data folder, then
`docker exec -u www-data moodle-web php /var/www/moodledata/setup_bbms.php`) makes, idempotently:

- web services and REST switched on;
- user `bbms-webservice` (auth "webservice"), with role `bbmsws` at system level holding only the capabilities the two
  calls need (user details and identity fields, course view, completion report);
- external service "BBMS" with exactly `core_user_get_users_by_field` and `core_completion_get_course_completion_status`,
  restricted to that user, and its token (written to the data folder, never printed);
- a test course `laser-test` (id 2): one page, "Laser safety (test)"; viewing it completes the activity, which completes
  the course. Self-enrolment is on so any BBMS member who logs in can take it.

`oauth_issuer.php` makes the OAuth 2 service "BBMS" (login page only, no email confirmation, as BBMS only lets
confirmed addresses through) with the endpoints and field mappings `sub → idnumber`, `email`, `given_name → firstname`,
`family_name → lastname`, and switches on the OAuth 2 login. It reads the client id and secret from
`/var/www/moodledata/bbms-client.json` (`{"id": "…", "secret": "…"}`, from `manage.py setup_moodle_sso` on staging) and
deletes the file. Staging must already have `OIDC_RSA_PRIVATE_KEY`, or Moodle's discovery gets a 404.

## On staging

- `OIDC_RSA_PRIVATE_KEY` and `MOODLE_TOKEN` are secrets in `.do/staging.yaml` (values in `~/.config/bbms-do/staging.env`).
- Admin → Settings → Moodle's address: `https://moodle.165-232-43-142.sslip.io:8443`.
- Equipment → the laser cutter → Moodle course id `2`.

## Removing it

```sh
docker rm -f moodle-web moodle-db && docker volume rm moodle-test-pgdata
rm -rf /root/moodle-test /etc/nginx/moodle-test /etc/nginx/sites-*/moodle-test /etc/cron.d/moodle-test
systemctl reload nginx
```

Then clear Moodle's address on staging, drop the two secrets from `.do/staging.yaml`, and close the droplet's outbound
rules again if nothing else needs them (then delete `no-proxy.conf` and restart Docker).
