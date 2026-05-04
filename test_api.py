import requests
import json

# Let's get citations for a famous paper: Attention Is All You Need
url = "https://api.semanticscholar.org/graph/v1/paper/204e3073870fae3d05bcbc2f6a8e263d9b72e776?fields=citations.contexts,citations.title"
r = requests.get(url)
print(json.dumps(r.json(), indent=2)[:1000])
