import yaml

with open('config.yaml', 'r') as f:
    config = yaml.safe_load(f)

if 'library' not in config:
    config['library'] = {}

config['library']['preserved_duos'] = [
    "Walker & Royce",
    "Chase & Status",
    "Camo & Krooked",
    "Amyl & The Sniffers"
]

with open('config.yaml', 'w') as f:
    yaml.safe_dump(config, f, sort_keys=False)
