"""Turns a request into a proposal. Proposes only: nothing runs until the user approves.

The project rules live here for both paths: the LLM agent (agent.py) picks an action and comes through here,
and these keyword rules answer directly when no API key is set or the model is unavailable.
"""
import re

from .hosting import PLATFORM_TARGETS
from .plans import cost_change

CLOUD_WORDS = {'aws': 'aws', 'amazon': 'aws', 'gcp': 'gcp', 'google': 'gcp', 'digitalocean': 'digitalocean', 'hetzner': 'hetzner', 'hostinger': 'hostinger'}
CLOUD_NAMES = {'aws': 'AWS', 'gcp': 'GCP', 'digitalocean': 'DigitalOcean', 'hetzner': 'Hetzner', 'hostinger': 'Hostinger'}
CLOUD_PATTERN = '|'.join(CLOUD_WORDS)
HELP = 'Try "deploy to aws", "switch to gcp", "roll back", "plan on aws", "check aws connection", "destroy aws" or "refresh costs".'

# A keyword inside a question or a "don't" is not a request ("why did the deploy fail?", "don't destroy aws"). "Can you
# deploy?" is one. ponytail: word lists, so unusual phrasing can slip through; the approval step still catches it.
NOT_A_REQUEST = (r"\b(not|cannot|never|dont|cancel|stop|avoid|why|whats?|how|when|where|whether|if|show|tell|explain)\b|n['\u2019]t\b"
                 r'|^\W*(who|which|is|are|was|were|does|did|has|have|should|do (i|we|you|they)|(can|could|would|will|may)(?! you))\b')
SWITCH = r'\b(switch|move|migrate|hop)\b'
ROLLBACK = r'\b(roll ?back|undo|revert)\b'
DESTROY = r'\b(destroy|delete|tear ?down|remove)\b'


def _has(pattern, text):
    return re.search(pattern, text) is not None


def proposal_for(text, project):
    text = str(text or '').lower()
    connected = list(project['clouds'])
    clouds = [CLOUD_WORDS[word] for word in re.findall(rf'\b({CLOUD_PATTERN})\b', text)]
    active, previous = project.get('active'), project.get('previous')
    # Every server still billed. Switches keep the old server, and switching again keeps that one too, so 'previous'
    # alone can miss some: the backend works the full list out from the project's history. None means it could not
    # (then no estimate is shown rather than a wrong one).
    billed = project['servers'] if 'servers' in project else [active, previous]

    # A site on a hosting platform (Vercel, Cloudflare Pages) has that platform as its active one. Cloudhop's cloud
    # actions do not apply to it, so say where it runs instead.
    on_platform = None
    if active and active not in CLOUD_NAMES:
        name = PLATFORM_TARGETS.get(active, {}).get('name', 'a hosting platform')
        on_platform = {'reply': f'App runs on {name}, which deploys it on each push. To move it, open the Hosting tab.'}

    def costs(target, standby=None):
        return None if billed is None else cost_change(billed, target, standby=standby)

    def require_connected(cloud):
        return None if cloud in connected else {'reply': f'{CLOUD_NAMES[cloud]} is not connected yet.'}

    def only_or(cloud):
        return cloud or (None if on_platform else active) or (connected[0] if len(connected) == 1 else None)

    if _has(NOT_A_REQUEST, text):
        return {'reply': f'Nothing proposed: that reads as a question or a request not to do something. {HELP}'}
    if on_platform and _has(r'\b(switch|move|migrate|hop|roll ?back|undo|revert)\b', text):
        return on_platform
    if _has(r'\bcosts?\s+(to|of|for)\b', text) and _has(f'{SWITCH}|{ROLLBACK}|{DESTROY}', text):
        return {'reply': 'Is that about costs, or a change? Say "refresh costs" to see spending, or name just the change, like "switch to gcp".'}
    # "Undo the switch" is a rollback, unless it names a cloud the app is not on.
    undo_switch = _has(ROLLBACK, text) and _has(SWITCH, text)
    if undo_switch and clouds and clouds[-1] != active:
        return {'reply': f'App is not on {CLOUD_NAMES[clouds[-1]]}, so there is no switch to it to undo. Say "roll back" to go back to the previous cloud.'}
    if _has(SWITCH, text) and not undo_switch:
        target = re.search(rf'\bto\s+({CLOUD_PATTERN})\b', text)
        cloud = CLOUD_WORDS[target.group(1)] if target else (clouds[-1] if clouds else None)
        if not cloud:
            return {'reply': 'Which cloud should it move to?'}
        if cloud == active:
            return {'reply': f'App is already on {CLOUD_NAMES[cloud]}.'}
        if not active:
            return {'reply': 'Nothing is deployed yet. Deploy first, then switch.'}
        if project.get('portability') in ('redesign', 'blocked'):
            return {'reply': 'Switch refused: portability report found parts that cannot move automatically. Fix those first.'}
        return require_connected(cloud) or {
            'action': 'switch', 'cloud': cloud, 'source': active, 'costChange': costs(cloud, standby=active),
            'summary': f'Move app from {CLOUD_NAMES[active]} to {CLOUD_NAMES[cloud]}',
            'warnings': [
                'App stops accepting requests while the database is copied. Larger databases mean longer downtime.',
                'Public address changes. Update your DNS afterwards.',
                f'Both clouds bill until you destroy {CLOUD_NAMES[active]}.',
            ],
        }
    if _has(ROLLBACK, text):
        if not previous or not active:
            return {'reply': 'There is no previous cloud to roll back to.'}
        return {
            'action': 'rollback', 'cloud': previous, 'source': active, 'costChange': costs(previous, standby=active),
            'summary': f'Go back from {CLOUD_NAMES[active]} to {CLOUD_NAMES[previous]}',
            'warnings': [f'Data written on {CLOUD_NAMES[active]} since the switch will not be copied back.'],
        }
    if _has(DESTROY, text):
        if len(set(clouds)) > 1:
            return {'reply': 'Destroy one cloud at a time. Say which one, like "destroy aws".'}
        cloud = clouds[0] if clouds else None
        if not cloud:
            return {'reply': 'Say which cloud to destroy.'}
        return require_connected(cloud) or {
            'action': 'destroy', 'cloud': cloud, 'source': '', 'confirmText': cloud,
            'summary': f'Permanently delete everything Cloudhop created on {CLOUD_NAMES[cloud]}',
            'warnings': ['This is your live cloud. Your app and its database will be gone.' if cloud == active else 'Its database copy will be gone, so rolling back will no longer be possible.'],
        }
    first = clouds[0] if clouds else None
    if _has(r'\b(cost|costs|spend|credit|credits|bill|refresh)\b', text):
        cloud = only_or(first)
        if not cloud:
            return on_platform or {'reply': 'Connect a cloud first.'}
        return require_connected(cloud) or {'action': 'report', 'cloud': cloud, 'source': '', 'summary': f'Refresh cost data from {CLOUD_NAMES[cloud]}', 'warnings': ['AWS charges about $0.01 for each cost query.'] if cloud == 'aws' else []}
    if _has(r'\b(verify|check|test)\b', text):
        cloud = only_or(first)
        if not cloud:
            return on_platform or {'reply': 'Connect a cloud first.'}
        return require_connected(cloud) or {'action': 'verify', 'cloud': cloud, 'source': '', 'summary': f'Check connection to {CLOUD_NAMES[cloud]}', 'warnings': []}
    if _has(r'\bplan\b', text):
        cloud = only_or(first)
        if not cloud:
            return on_platform or {'reply': 'Connect a cloud first.'}
        return require_connected(cloud) or {'action': 'plan', 'cloud': cloud, 'source': '', 'summary': f'Preview changes on {CLOUD_NAMES[cloud]} without applying them', 'warnings': []}
    if _has(r'\b(deploy|ship|launch|release|update)\b', text):
        if on_platform:
            return on_platform
        cloud = only_or(first)
        if not cloud:
            return {'reply': 'Say which cloud to deploy to.'}
        if active and cloud != active:
            return {'reply': f'App runs on {CLOUD_NAMES[active]}. Say "switch to {cloud}" to move it.'}
        return require_connected(cloud) or {
            'action': 'deploy', 'cloud': cloud, 'source': '', 'costChange': None if active else costs(cloud),
            'summary': f'Deploy latest default branch to {CLOUD_NAMES[cloud]}',
            'warnings': ['Creates one small VM and a public address. You start paying the cloud provider.'],
        }
    return {'reply': HELP}
