"""Every integration, registered explicitly. Vendor libraries are imported only below here."""

from crate_digger.integrations.beatport.plugin import Beatport
from crate_digger.integrations.beets.plugin import Beets
from crate_digger.integrations.openai_decisions.plugin import OpenAIDecisions
from crate_digger.integrations.rekordbox.plugin import Rekordbox
from crate_digger.integrations.soundcloud.plugin import SoundCloud
from crate_digger.integrations.streamrip.plugin import Streamrip
from crate_digger.integrations.tidal.plugin import Tidal
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001
from crate_digger.plugins import Registry

# Registration order is the default config order; for collections it is metadata precedence.
REGISTRY = Registry(
    [Rekordbox, OpenAIDecisions, Tracklists1001, Tidal, SoundCloud, Beatport, Streamrip, Beets]
)
