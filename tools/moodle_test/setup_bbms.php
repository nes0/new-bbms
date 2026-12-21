<?php
// Test Moodle for BBMS staging: the web-service account, role, service and token, and a test course with completion.
// Idempotent. Writes the token to /var/www/moodledata/bbms-token (readable by www-data only); never prints it.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->dirroot . '/user/lib.php');
require_once($CFG->dirroot . '/course/lib.php');
require_once($CFG->dirroot . '/course/modlib.php');
require_once($CFG->libdir . '/completionlib.php');
require_once($CFG->dirroot . '/completion/criteria/completion_criteria_activity.php');
\core\session\manager::set_user(get_admin());
$sys = context_system::instance();

set_config('enablewebservices', 1);
set_config('webserviceprotocols', 'rest');
set_config('enablecompletion', 1);

// The account.
$user = $DB->get_record('user', ['username' => 'bbms-webservice', 'deleted' => 0]);
if (!$user) {
    $id = user_create_user((object) [
        'username' => 'bbms-webservice', 'auth' => 'webservice', 'firstname' => 'BBMS', 'lastname' => 'Web service',
        'email' => 'bbms-webservice@example.com', 'confirmed' => 1, 'mnethostid' => $CFG->mnet_localhost_id,
        'password' => random_string(32)], false, false);
    $user = $DB->get_record('user', ['id' => $id]);
}
// Enable the web-service auth plugin so the account can hold tokens.
$auths = array_filter(explode(',', get_config('core', 'auth')));
foreach (['webservice', 'oauth2'] as $a) { if (!in_array($a, $auths)) { $auths[] = $a; } }
set_config('auth', implode(',', $auths));

// The role: only what the two functions need.
$roleid = $DB->get_field('role', 'id', ['shortname' => 'bbmsws']);
if (!$roleid) {
    $roleid = create_role('BBMS web service', 'bbmsws', 'Lets BBMS find users and read course completion.');
    set_role_contextlevels($roleid, [CONTEXT_SYSTEM]);
}
foreach (['webservice/rest:use', 'moodle/user:viewdetails', 'moodle/user:viewalldetails',
          'moodle/user:viewhiddendetails', 'moodle/site:viewuseridentity', 'moodle/course:view',
          'moodle/course:viewhiddencourses', 'report/completion:view', 'moodle/course:useremail'] as $cap) {
    assign_capability($cap, CAP_ALLOW, $roleid, $sys->id, true);
}
role_assign($roleid, $user->id, $sys->id);

// The service, with exactly two functions.
$service = $DB->get_record('external_services', ['shortname' => 'bbms']);
if (!$service) {
    $sid = $DB->insert_record('external_services', (object) ['name' => 'BBMS', 'shortname' => 'bbms', 'enabled' => 1,
        'requiredcapability' => '', 'restrictedusers' => 1, 'component' => null, 'timecreated' => time(),
        'timemodified' => time(), 'downloadfiles' => 0, 'uploadfiles' => 0]);
    $service = $DB->get_record('external_services', ['id' => $sid]);
}
foreach (['core_user_get_users_by_field', 'core_completion_get_course_completion_status'] as $fn) {
    if (!$DB->record_exists('external_services_functions', ['externalserviceid' => $service->id, 'functionname' => $fn])) {
        $DB->insert_record('external_services_functions', (object) ['externalserviceid' => $service->id, 'functionname' => $fn]);
    }
}
if (!$DB->record_exists('external_services_users', ['externalserviceid' => $service->id, 'userid' => $user->id])) {
    $DB->insert_record('external_services_users', (object) ['externalserviceid' => $service->id, 'userid' => $user->id,
        'iprestriction' => null, 'validuntil' => null, 'timecreated' => time()]);
}
$tokenfile = $CFG->dataroot . '/bbms-token';
if (!file_exists($tokenfile)) {
    $token = \core_external\util::generate_token(EXTERNAL_TOKEN_PERMANENT, $service, $user->id, $sys, 0, '', 'BBMS staging');
    umask(0077);
    file_put_contents($tokenfile, $token);
}

// A test course: one page; viewing it completes the activity, which completes the course. Members self-enrol.
$course = $DB->get_record('course', ['shortname' => 'laser-test']);
if (!$course) {
    $course = create_course((object) ['fullname' => 'Laser cutter induction (test)', 'shortname' => 'laser-test',
        'category' => 1, 'enablecompletion' => 1, 'format' => 'topics', 'numsections' => 1,
        'summary' => 'A test course for BBMS staging. Open the page to finish it.']);
}
if (!$DB->record_exists('page', ['course' => $course->id])) {
    $page = (object) ['modulename' => 'page', 'module' => $DB->get_field('modules', 'id', ['name' => 'page']), 'course' => $course->id, 'section' => 1, 'visible' => 1,
        'name' => 'Laser safety (test)', 'intro' => '', 'introformat' => FORMAT_HTML,
        'content' => '<p>Opening this page finishes the test course.</p>', 'contentformat' => FORMAT_HTML,
        'display' => 5, 'completion' => COMPLETION_TRACKING_AUTOMATIC, 'completionview' => 1,
        'printintro' => 0, 'printlastmodified' => 0];
    $info = add_moduleinfo($page, $course);
    $criterion = new completion_criteria_activity();
    $data = (object) ['id' => $course->id, 'criteria_activity' => [$info->coursemodule => 1]];
    $criterion->update_config($data);
    $agg = new completion_aggregation(['course' => $course->id, 'criteriatype' => null]);
    $agg->setMethod(COMPLETION_AGGREGATION_ALL);
    $agg->save();
    $self = enrol_get_plugin('self');
    foreach (enrol_get_instances($course->id, false) as $instance) {
        if ($instance->enrol === 'self') { $self->update_status($instance, ENROL_INSTANCE_ENABLED); $selfid = $instance->id; }
    }
    if (empty($selfid)) { $self->add_instance($course, ['status' => ENROL_INSTANCE_ENABLED, 'customint6' => 1]); }
}
echo "account {$user->id}, role {$roleid}, service {$service->id}, course {$course->id}\n";
echo 'token file: ' . (file_exists($tokenfile) ? 'present' : 'MISSING') . "\n";
