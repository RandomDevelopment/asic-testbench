# Appliance footer evidence after producer admission

Before is the actual accepted main source ceb42ddad2386f685c43948ea732b1b682b633f4. After is actual PR170 source f990ff1c107409b44c1c46af47a550bc63297b80. Each is a real runtime image built from its Git archive with the repository Dockerfile. After uses the baked APP_REVISION from the build, without a runtime revision override or alternate source mount.

Chromium captured the real login page at 1280x800 and 375x800. Both use empty forms, an ephemeral test application key and array sessions/cache. No customer data, database, live hardware or production deployment is involved. The private internal network and probe containers were removed, and cleanup passed. The two before/after pairs preserve the accepted focus-revealed skip link.

The after image configuration, effective Laravel revision, visible first 12 characters and full code title match the actual source commit. The probe verified the footer at the viewport bottom, no horizontal overflow, no browser errors and keyboard skip-link behavior. public-proof.json records source/archive/image identities, observed values, image archive hash, timings and proof limits. Image config ID, Git SHA and any registry manifest digest are distinct identities.

The HTTP probe used PHP's built-in server inside the production runtime image. This is current image and rendering proof. It does not claim a signed release, Nginx/FPM deployment, final MVP disk acceptance or the identity of a future combined artifact. Canonical Full CI remains required on the actual PR head. Original source review and historical screenshots remain preserved at evidence commit 09cdbf11608a2618d1737fcdae698034629f6dc1.
