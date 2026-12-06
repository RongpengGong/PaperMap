"""A continuous palette behind the existing AppKit window title and traffic lights."""

import AppKit as A
import objc

from .themes import cap_colors

THEME = {"palette": "blue", "mode": "system"}
_TINTS = []


class PaperMapTitlebarMaterial(A.NSVisualEffectView):
    def hitTest_(self, point):
        # The title bar owns dragging, double-clicks and its standard buttons.
        return None


class PaperMapTitlebarTint(A.NSView):
    def drawRect_(self, rect):
        dark = self.effectiveAppearance().bestMatchFromAppearancesWithNames_(
            [A.NSAppearanceNameAqua, A.NSAppearanceNameDarkAqua]
        ) == A.NSAppearanceNameDarkAqua
        color = A.NSColor.colorWithSRGBRed_green_blue_alpha_
        left_hex, right_hex = cap_colors(THEME["palette"], dark, THEME["mode"] == "black", THEME["mode"] == "white")
        def stop(value):
            return color(*(int(value[i:i+2], 16) / 255 for i in (1, 3, 5)), 1)
        left, right = stop(left_hex), stop(right_hex)
        if A.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceTransparency():
            left.setFill()
            A.NSRectFill(rect)
            return
        gradient = A.NSGradient.alloc().initWithStartingColor_endingColor_(left, right)
        gradient.drawInRect_angle_(self.bounds(), 0)

    def viewDidChangeEffectiveAppearance(self):
        objc.super(PaperMapTitlebarTint, self).viewDidChangeEffectiveAppearance()
        self.setNeedsDisplay_(True)

    def refreshTint_(self, notification):
        self.setNeedsDisplay_(True)


def apply_titlebar(window):
    """Called by pywebview's synchronous Cocoa before_show event."""
    native = window.native
    if native.respondsToSelector_("setTitlebarSeparatorStyle:"):
        native.setTitlebarSeparatorStyle_(A.NSTitlebarSeparatorStyleNone)
    close = native.standardWindowButton_(A.NSWindowCloseButton)
    if close is None:
        return
    bar = close.superview()
    frame = native.contentView().superview()
    # Some AppKit layouts group the buttons. Find their full-width title bar.
    controls = close
    while bar is not None and bar != frame and bar.bounds().size.width < native.frame().size.width - 1:
        controls, bar = bar, bar.superview()
    if bar is None or bar == frame:
        return
    anchor = next((child for child in bar.subviews() if child == controls or child.isKindOfClass_(A.NSControl)), controls)
    container = bar
    while container.superview() is not None and container.superview() != frame:
        container = container.superview()

    material = PaperMapTitlebarMaterial.alloc().initWithFrame_(bar.bounds())
    material.setMaterial_(A.NSVisualEffectMaterialTitlebar)
    material.setBlendingMode_(A.NSVisualEffectBlendingModeBehindWindow)
    material.setState_(A.NSVisualEffectStateFollowsWindowActiveState)
    material.setAccessibilityElement_(False)
    resize = A.NSViewWidthSizable | A.NSViewHeightSizable
    material.setAutoresizingMask_(resize)
    tint = PaperMapTitlebarTint.alloc().initWithFrame_(material.bounds())
    tint.setAutoresizingMask_(resize)
    tint.setAccessibilityElement_(False)
    material.addSubview_(tint)
    _TINTS.append(tint)
    set_appearance(native)
    bar.addSubview_positioned_relativeTo_(material, A.NSWindowBelow, anchor)
    # Tint the container while retaining AppKit's native title-bar double-click action.
    # pywebview initially gives this container an opaque window background.
    if container.respondsToSelector_("setBackgroundColor:"):
        container.setBackgroundColor_(A.NSColor.clearColor())

    center = A.NSWorkspace.sharedWorkspace().notificationCenter()
    center.addObserver_selector_name_object_(
        tint, "refreshTint:", A.NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification, None
    )
    def closed():
        center.removeObserver_(tint)
        _TINTS.remove(tint)
    window.events.closed += closed


class PaperMapSidebarButton(A.NSButton):
    @objc.IBAction
    def toggleSidebar_(self, sender):
        self.queryPage_("window.pmDesktopSidebar?.toggle()")

    def queryPage_(self, script):
        page = self.window().contentView() if self.window() else None
        if page is None or not page.respondsToSelector_("evaluateJavaScript:completionHandler:"):
            return

        def update(label, error):
            if error:
                return
            self.setEnabled_(bool(label))
            if label:
                self.setToolTip_(label)
                self.setAccessibilityLabel_(label)

        page.evaluateJavaScript_completionHandler_(script, update)


def install_sidebar_button(window):
    """Attach a standard sidebar control to the main window's traffic-light group."""
    import WebKit
    from PyObjCTools import AppHelper
    from webview.platforms.cocoa import BrowserView

    native = window.native
    native.setTitleVisibility_(A.NSWindowTitleHidden)
    # Mark only this main web view. Browsers and the separate workbench have no toggle.
    page = BrowserView.instances[window.uid].webview
    marker = WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
        "window.pmHasSidebarButton = true;", WebKit.WKUserScriptInjectionTimeAtDocumentStart, True
    )
    page.configuration().userContentController().addUserScript_(marker)

    accessory = A.NSTitlebarAccessoryViewController.new()
    view = A.NSView.alloc().initWithFrame_(A.NSMakeRect(0, 0, 52, 24))
    btn = PaperMapSidebarButton.alloc().initWithFrame_(A.NSMakeRect(14, 1, 30, 24))
    btn.setTitle_("")
    btn.setBordered_(False)
    btn.setImagePosition_(A.NSImageOnly)
    btn.setImage_(A.NSImage.imageWithSystemSymbolName_accessibilityDescription_("sidebar.left", None))
    btn.setBezelStyle_(A.NSBezelStyleToolbar)
    btn.setIdentifier_("PaperMapSidebarToggle")
    btn.setTarget_(btn)
    btn.setAction_("toggleSidebar:")
    btn.setEnabled_(False)
    view.addSubview_(btn)
    accessory.setView_(view)
    accessory.setLayoutAttribute_(A.NSLayoutAttributeLeft)
    native.addTitlebarAccessoryViewController_(accessory)

    lights = [native.standardWindowButton_(kind) for kind in
              (A.NSWindowCloseButton, A.NSWindowMiniaturizeButton, A.NSWindowZoomButton)]
    # Scale the system artwork and its hit target together, keeping the original actions.
    sizes = [light.bounds().size for light in lights]

    def align_controls(_=None):
        if native.styleMask() & A.NSWindowStyleMaskFullScreen or not btn.window():
            return
        for index, (light, size) in enumerate(zip(lights, sizes)):
            parent = light.superview()
            if parent is None:
                return
            width, height = size.width * 7 / 6, size.height * 7 / 6
            center_y = A.NSMidY(parent.bounds()) - 1
            light.setFrame_(A.NSMakeRect(17 + 23 * index - width / 2, center_y - height / 2, width, height))
            light.setBoundsSize_(size)
        zoom = lights[-1]
        center = view.convertPoint_fromView_((A.NSMidX(zoom.bounds()), A.NSMidY(zoom.bounds())), zoom)
        btn.setFrameOrigin_((center.x + 35 - A.NSMidX(btn.bounds()), center.y - A.NSMidY(btn.bounds())))

    center = A.NSNotificationCenter.defaultCenter()
    observers = [center.addObserverForName_object_queue_usingBlock_(name, native, None, align_controls)
                 for name in (A.NSWindowDidResizeNotification, A.NSWindowDidBecomeKeyNotification,
                              A.NSWindowDidExitFullScreenNotification)]

    def closed():
        for observer in observers:
            center.removeObserver_(observer)

    window.events.closed += closed
    AppHelper.callAfter(align_controls)

    def loaded():
        AppHelper.callAfter(btn.queryPage_, "window.pmDesktopSidebar?.label()")

    window.events.loaded += loaded


def set_appearance(native) -> None:
    """Force light/dark window chrome when the user picked one (None = follow macOS)."""
    mode = THEME["mode"]
    name = {"light": A.NSAppearanceNameAqua, "white": A.NSAppearanceNameAqua, "dark": A.NSAppearanceNameDarkAqua,
            "black": A.NSAppearanceNameDarkAqua}.get(mode)
    native.setAppearance_(A.NSAppearance.appearanceNamed_(name) if name else None)


def apply_theme(window, palette: str, mode: str) -> None:
    """Live theme change from Settings (call on the main thread)."""
    THEME.update(palette=palette, mode=mode)
    set_appearance(window.native)
    for tint in _TINTS:
        tint.setNeedsDisplay_(True)
