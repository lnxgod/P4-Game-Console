import http.client, ssl, urllib.request
with urllib.request.urlopen('http://127.0.0.1:9090/health', timeout=3) as response:
    assert response.status == 200
context = ssl.create_default_context(cafile='/gateway/cert.pem')
context.check_hostname = False  # Pin the existing self-signed server identity.
connection = http.client.HTTPSConnection('127.0.0.1', 3001, context=context, timeout=3)
try:
    connection.request('GET', '/', headers={'Host': 'workshop.test:9443'})
    response = connection.getresponse()
    assert response.status == 302
    assert response.getheader('Location') == '/_workshop/login'
    response.read()
    connection.request('GET', '/_workshop/login')
    response = connection.getresponse()
    assert response.status == 200
    assert response.getheader('Content-Type').split(';')[0] == 'text/html'
    assert b'Open my workshop' in response.read()
finally:
    connection.close()
