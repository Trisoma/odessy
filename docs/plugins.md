# Plugins in Odessy

Open **Plugins** in the left navigation. **Discover** reads third-party catalog
metadata; opening an entry does not install or run it. Search accepts a plugin
name or an exact public npm package name.

To try the qualified native bundle in this preview:

1. Search for `@qqiqiq/dsh-calculator` and open **Calculator**.
2. Review the package, version, license and compatibility details.
3. Select **Install plugin**, then **Confirm**. Third-party native code runs with
   the Harness runtime's permissions; install only code you trust.
4. Create a **New chat**, confirm **Start new session**, and open **Chat**. Use
   the Harness engine and a configured model that supports tool calls. Ask it to
   use the native calculator for `137 * 29`. The expected result is `3973`.
5. In **Plugins → Installed**, open Calculator and select **Disable**, then
   **Confirm**. Start another fresh chat to verify that `calculate` is absent.

Changes apply to new Harness sessions. Existing sessions keep loaded plugins;
close and reopen them after a change. Custom/legacy-engine chats do not gain
Harness native plugins. Disabling retains package files so existing sessions
are not broken. Odessy's built-in bridge stays enabled.

The catalog includes packages that are not qualified for this preview. A detail
page with a disabled Install button explains why: DSH-only browser panels need
React and frontend services that Flutter does not provide, and dependencies,
install scripts or other runtime requirements need separate qualification.
Odessy currently installs the reviewed dependency-free calculator version 1.2.0
against its pinned DSH 0.2.1-rc.2, not arbitrary packages or versions.

A failed preflight does not replace the active profile's bundle list. Retry only
after checking the error. Marketplace support here is a source/desktop-preview
feature; no installer or existing installation was modified.

For implementation provenance and exact validation limits, see
[the verification record](verification/dsh-marketplace-decisions.md).
