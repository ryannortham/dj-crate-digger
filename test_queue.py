import requests

res = requests.get('http://localhost:8000/api/v1/queue')
data = res.json()
found = False
for row in data:
    for artist_obj in row.get("parsed_artists", []):
        name = artist_obj["name"]
        if "Walker" in name:
            print("Found in queue:", name)
            found = True
if not found:
    print("Walker not found in queue parsed_artists. Maybe there are no Walker & Royce tracks in the queue.")

res = requests.get('http://localhost:8000/api/v1/reports')
reports = res.json()
if reports:
    rep_id = reports[0]["id"]
    res = requests.get(f'http://localhost:8000/api/v1/reports/{rep_id}')
    data = res.json()
    for row in data.get("payload", {}).get("rows", []):
        for artist_obj in row.get("parsed_artists", []):
            name = artist_obj["name"]
            if "Walker" in name:
                print("Found in report:", name)
