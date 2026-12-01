import requests

r = requests.get('http://127.0.0.1:8000/vendor/preview/', timeout=10)
print('Status:', r.status_code)
print('Has header:', b'<header class="main-header">' in r.content)
print('Has nav links:', b'nav-link' in r.content)
print('Has mobile menu:', b'mobile-menu-button' in r.content)
