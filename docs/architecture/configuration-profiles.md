# Configuration profiles

MegaMiner, Random Development and custom installations share one application. Site policy belongs in a profile. A profile can select supported firmware, but it cannot establish hardware compatibility or grant permission to write.

See [versioned profiles](../development/profiles.md) for administration, [defaults](../../config/profiles.php) for the shipped values and [profile tests](../../tests/Database/ProfileTest.php) for validation and history.

A future customer installation link may preselect an organization, channel, catalog or batch workflow. Keep credentials, private download access and customer records out of shareable links. Supply secrets during setup through the site's approved store.
