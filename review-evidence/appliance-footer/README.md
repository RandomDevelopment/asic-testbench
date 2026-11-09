# Appliance build footer review evidence

These full-page Chromium captures show the actual application login route at 1280 x 800 and 375 x 800.

Before uses the layout and application configuration from 9e040e1f6caf39354574d86d4fe4bf0c2b0ee8d4. After uses exact source head f0254462e8e804e4404255bb108216eaf1d7feee. Both use the same isolated test image and an empty login form. No fixtures, customer data, credentials or hardware are loaded. APP_REVISION is set to the source SHA in the after capture environment. These screenshots verify application rendering, not a complete production-image build or deployment.

The capture assertions passed for the visible short hash, full hash title, footer position at the bottom of each viewport, lack of horizontal overflow, and absence of browser errors. Containers and their private network were removed after capture.
