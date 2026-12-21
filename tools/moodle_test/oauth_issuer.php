<?php
// Test Moodle: the "Log in with BBMS" OAuth 2 service (spec 06 §6.12). Reads the client id and secret from
// /var/www/moodledata/bbms-client.json (deleted afterwards); never prints them. Idempotent on the issuer's name.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
\core\session\manager::set_user(get_admin());
$site = 'https://bbms-staging-apbzw.ondigitalocean.app';
$file = $CFG->dataroot . '/bbms-client.json';
$client = json_decode(file_get_contents($file));
$issuer = null;
foreach (\core\oauth2\api::get_all_issuers() as $i) { if ($i->get('name') === 'BBMS') { $issuer = $i; } }
$data = (object) ['name' => 'BBMS', 'image' => $site . '/static/favicon.ico', 'baseurl' => $site . '/o',
    'clientid' => $client->id, 'clientsecret' => $client->secret, 'loginscopes' => 'openid profile email',
    'loginscopesoffline' => 'openid profile email', 'loginparams' => '', 'loginparamsoffline' => '',
    'alloweddomains' => '', 'showonloginpage' => \core\oauth2\issuer::LOGINONLY, 'basicauth' => 0,
    'requireconfirmation' => 0, 'enabled' => 1, 'servicetype' => ''];
if ($issuer) { $data->id = $issuer->get('id'); $issuer = \core\oauth2\api::update_issuer($data); }
else { $issuer = \core\oauth2\api::create_issuer($data); }
$id = $issuer->get('id');
foreach (\core\oauth2\api::get_endpoints($issuer) as $e) { \core\oauth2\api::delete_endpoint($e->get('id')); }
foreach (['authorization_endpoint' => '/o/authorize/', 'token_endpoint' => '/o/token/',
          'userinfo_endpoint' => '/o/userinfo/', 'discovery_endpoint' => '/o/.well-known/openid-configuration'] as $n => $p) {
    \core\oauth2\api::create_endpoint((object) ['issuerid' => $id, 'name' => $n, 'url' => $site . $p]);
}
foreach (\core\oauth2\api::get_user_field_mappings($issuer) as $m) { \core\oauth2\api::delete_user_field_mapping($m->get('id')); }
foreach (['sub' => 'idnumber', 'email' => 'email', 'given_name' => 'firstname', 'family_name' => 'lastname'] as $ext => $int) {
    \core\oauth2\api::create_user_field_mapping((object) ['issuerid' => $id, 'externalfield' => $ext, 'internalfield' => $int]);
}
$auths = array_filter(explode(',', get_config('core', 'auth')));
if (!in_array('oauth2', $auths)) { $auths[] = 'oauth2'; set_config('auth', implode(',', $auths)); }
\core\plugininfo\auth::enable_plugin('oauth2', 1);
unlink($file);
echo "issuer $id: ", count(\core\oauth2\api::get_endpoints($issuer)), " endpoints, ",
     count(\core\oauth2\api::get_user_field_mappings($issuer)), " mappings; auth = ", get_config('core', 'auth'), "\n";
