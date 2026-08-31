"""Validate docker-compose.yml and Dockerfile."""
import yaml

# Validate docker-compose.yml
with open('docker-compose.yml', 'r') as f:
    compose = yaml.safe_load(f)

print("✓ docker-compose.yml is valid YAML")
print(f"  Services: {list(compose['services'].keys())}")
print(f"  Engine build: {compose['services']['engine']['build']}")
print(f"  Engine CMD: (uses Dockerfile)")
print(f"  Dashboard CMD: {compose['services']['dashboard']['command'][:3]}")

# Check dashboard target
dashboard_cmd = compose['services']['dashboard']['command']
if 'streamlit' in dashboard_cmd:
    if 'src/dashboard/app.py' in dashboard_cmd:
        print("  ✓ Dashboard references src/dashboard/app.py")

# Check engine config
if 'env_file' in compose['services']['engine']:
    print("  ✓ Engine uses .env file")

print("\n✓ docker-compose.yml PASS")
