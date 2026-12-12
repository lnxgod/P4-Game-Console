"""Additional public station package payload. Kept in sync with install-payload.sh."""
PUBLIC_FILES = {
    'etc/gamechangers/point/publisher.pem',
    'usr/local/lib/gamechangers-point/version',
    'usr/local/lib/gamechangers-point/point_update.py',
    'usr/local/lib/gamechangers-point/install_ui.py',
    'usr/local/lib/gamechangers-point/seed_lessons.py',
    'etc/systemd/system/gamechangers-courseware-activate.service.d/r39-seed.conf',
    *(f'usr/share/gamechangers-point/lessons/{name}' for name in ('manifest.json','manifest.json.sig','lessons.tar.gz')),
    'usr/local/lib/codex-tools/point_web.py',
    'usr/share/codex-desktop/flash/kid/point-updates.js',
    *(f'usr/lib/systemd/system/gamechangers-point-{unit}' for unit in
      ('check.service','install.service','check.timer')),
}
PUBLIC_LINKS = {'etc/systemd/system/timers.target.wants/gamechangers-point-check.timer':
                '../../../../usr/lib/systemd/system/gamechangers-point-check.timer'}
