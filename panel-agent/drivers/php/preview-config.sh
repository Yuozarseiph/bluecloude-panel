#!/usr/bin/env bash
# Fixed local runtime; no user-supplied code, paths, extensions or directives.
php_preview_fpm_config() {
    local id=$1
    [[ $id =~ ^bcphp-[a-f0-9]{20}$ ]] || return 1
    cat <<FPM
[global]
pid = /run/$id/fpm.pid
error_log = /run/$id/fpm-error.log
daemonize = no
log_limit = 1024
[$id]
user = $id
group = $id
listen = /run/$id/fpm.sock
listen.mode = 0660
listen.acl_users = www-data
pm = ondemand
pm.max_children = 2
pm.process_idle_timeout = 10s
pm.max_requests = 100
request_terminate_timeout = 10s
clear_env = yes
security.limit_extensions = .php
catch_workers_output = yes
php_admin_flag[display_errors] = off
php_admin_flag[log_errors] = on
php_admin_value[memory_limit] = 64M
php_admin_value[max_execution_time] = 5
php_admin_value[expose_php] = 0
FPM
}
php_preview_code() {
    local domain=$1
    preview_domain_valid "$domain" || return 1
    cat <<PHP
<?php
declare(strict_types=1);
header('Content-Type: application/json');
header('Cache-Control: no-store');
\$peerAccess = false;
foreach (glob('/var/lib/bluecloude-php-preview/*/runtime.php') ?: [] as \$peer) {
    if (\$peer !== __FILE__ && is_readable(\$peer)) { \$peerAccess = true; }
}
echo json_encode([
    'domain' => '$domain',
    'runtime' => PHP_VERSION,
    'sapi' => PHP_SAPI,
    'uid' => fileowner('/proc/self'),
    'panel_access' => is_readable('/etc/hosting-panel/port') || is_readable('/var/lib/hosting-panel/panel.sqlite3') || is_readable('/var/lib/bluecloude-preview-sites'),
    'peer_access' => \$peerAccess,
], JSON_THROW_ON_ERROR), "\\n";
PHP
}
