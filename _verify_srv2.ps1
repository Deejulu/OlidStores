$srv = Start-Process -FilePath ".venv\Scripts\python.exe" -ArgumentList "manage.py","runserver","--noreload","127.0.0.1:8000" -WorkingDirectory "C:\Users\user\Documents\web proj\E-Stores" -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 7
try {
    $env:PYTHONIOENCODING="utf-8"
    & ".venv\Scripts\python.exe" -c @"
import requests, re
r = requests.get('http://127.0.0.1:8000/')
h = r.text
print('status:', r.status_code)
print('hero video element:', '<video' in h and 'hero-video-bg' in h)
src = re.search(r'<source src=\"([^\"]+)\" type=\"video/mp4\">', h)
print('video source:', src.group(1) if src else 'NONE')
print('hero-video-overlay:', 'hero-video-overlay' in h)
m = re.search(r'--primary-color:\s*([^;]+);', h)
print('global theme:', m.group(1).strip() if m else 'n/a')
print('dropdown still has video option:', 'Video Background' in h)
"@
} finally {
    Stop-Process -Id $srv.Id -Force -ErrorAction SilentlyContinue
}
