"""The finite public asset set for laptop games and their Debian package."""
FILES = {
    '/play/'+name: ('play/'+name, mime)
    for mime, names in (
        ('text/javascript', ('arcade.js', 'patrol.js', 'rally.js', 'blocks.js','original.js','original-worker.js','original-vm.mjs','quickjs.mjs')),
        ('text/plain', ('LICENSE.quickjs.txt',)),
        ('text/css', ('arcade.css',)),
        ('image/webp', tuple(name+'.webp' for name in (
            'rally-space','rally-garden','rally-ocean','patrol-space','patrol-garden','patrol-ocean',
            'fox','hare','raccoon','frog','star','ship0','ship1','scout0','scout1','drone0','drone1'))))
    for name in names
}
