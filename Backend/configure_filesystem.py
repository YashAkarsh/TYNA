import requests; 
print(requests.post('http://localhost:8000/configure', json={'allowed_directories': [r'E:\Projects\TYNA\filesystem_mcp_testing']}).json())