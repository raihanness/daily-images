import http.client
import os

host = os.environ["ALLOWED_HOSTS"].split(",")[0]
conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=5)
conn.request("GET", "/login/", headers={"Host": host, "X-Forwarded-Proto": "https"})
raise SystemExit(0 if conn.getresponse().status == 200 else 1)
