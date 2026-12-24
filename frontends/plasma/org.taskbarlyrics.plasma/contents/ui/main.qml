import QtQuick
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import "highlight.js" as Highlight

PlasmoidItem {
    id: root

    compactRepresentation: CompactRepresentation {}
    fullRepresentation: FullRepresentation {}
    preferredRepresentation: compactRepresentation
    hideOnWindowDeactivate: !root.pinned

    // Keep the panel item hidden when inactive, while remaining visible in edit mode
    // or while expanded / configuring so users can always find and customize it.
    readonly property bool inEditMode: Boolean(
        Plasmoid.containment &&
        Plasmoid.containment.corona &&
        Plasmoid.containment.corona.editMode
    )

    readonly property int maxWidth: Plasmoid.configuration.maxWidth
    readonly property string sungColor: Plasmoid.configuration.sungColor
    readonly property string unsungColor: Plasmoid.configuration.unsungColor
    readonly property string overflowMode: Plasmoid.configuration.overflowMode
    readonly property bool hideWhenPaused: Plasmoid.configuration.hideWhenPaused
    readonly property int fontSize: Plasmoid.configuration.fontSize
    readonly property bool bold: Plasmoid.configuration.bold
    readonly property int overlayWidth: Plasmoid.configuration.overlayWidth
    readonly property int overlayHeight: Plasmoid.configuration.overlayHeight
    readonly property bool accentTint: Plasmoid.configuration.accentTint
    readonly property int bridgePort: {
        var p = Plasmoid.configuration.bridgePort;
        return (typeof p === "number" && p >= 1 && p <= 65535) ? Math.round(p) : 41937;
    }
    readonly property string bridgeBaseUrl: "http://127.0.0.1:" + root.bridgePort

    property bool pinned: false
    property bool bridgeConnected: false
    property bool daemonAvailable: false
    property int bridgeRev: -1
    property var bridgeState: null

    property string playbackStatus: "NoPlayer"
    property string playerName: ""
    property string lyricsStatus: "none"
    property string provider: ""
    property bool wordSynced: false
    property string trackTitle: ""
    property string trackArtist: ""
    property string trackAlbum: ""
    property real trackLength: 0.0
    property real lyricOffset: 0.0
    property real playbackRate: 1.0
    property string artPath: ""
    property string accentColor: ""

    property var lines: []
    property int lineIndex: -1
    property var activeLine: null
    property var nextLine: null
    property string trackKey: ""
    property string structureKey: ""
    property int structureRev: 0

    property real localAnchorPos: 0.0
    property double localAnchorMs: 0.0
    property real livePosition: 0.0
    property real liveSung: 0.0
    property real liveProgress: 0.0
    property int liveQuant: -1

    property bool _destroyed: false
    property bool _ready: false
    property int _pollToken: 0
    property var _activeXhr: null
    property var _actionXhrs: []
    property int _backoffStep: 0
    readonly property var _backoffDelays: [1000, 2000, 5000]

    readonly property bool hasTrack: (root.trackTitle.length > 0 || root.trackArtist.length > 0) && root.playbackStatus !== "NoPlayer"
    readonly property bool isPlaying: root.playbackStatus === "Playing"
    readonly property bool lyricsFound: root.lyricsStatus === "found" && root.lines && root.lines.length > 0
    readonly property bool hasActiveLine: root.lineIndex >= 0 && root.activeLine !== null && root.activeLine !== undefined

    readonly property bool hasDisplayableLyrics: root.lyricsStatus === "found" || (root.lyricsStatus === "loading" && root.expanded && root.pinned)
    readonly property bool shouldShow: root.bridgeConnected && root.daemonAvailable && root.hasDisplayableLyrics && (root.playbackStatus === "Playing" || (root.playbackStatus === "Paused" && !root.hideWhenPaused))

    readonly property var colors: Highlight.focusColors(root.accentColor, root.accentTint, root.sungColor, root.unsungColor)
    readonly property color baseColor: _rgbCsvToColor(root.colors.base, Qt.rgba(20 / 255, 38 / 255, 49 / 255, 1))
    readonly property color accentQtColor: _hexToColor(root.colors.accent, Qt.rgba(255 / 255, 180 / 255, 141 / 255, 1))

    Plasmoid.status: (root.shouldShow || root.expanded || Plasmoid.userConfiguring || root.inEditMode)
        ? PlasmaCore.Types.ActiveStatus
        : PlasmaCore.Types.HiddenStatus

    toolTipMainText: root.hasTrack
        ? (root.trackTitle.length > 0 ? root.trackTitle : root.trackArtist)
        : i18n("Lerico — Taskbar Lyrics")
    toolTipSubText: {
        if (!root.bridgeConnected) {
            return i18n("Lyrics bridge disconnected (127.0.0.1:%1)", root.bridgePort);
        }
        if (!root.daemonAvailable) {
            return i18n("Waiting for lyrics daemon");
        }
        if (!root.hasTrack) {
            return i18n("No media playing");
        }
        var parts = [];
        if (root.trackArtist.length > 0 && root.trackTitle.length > 0) {
            parts.push(root.trackArtist);
        }
        if (root.provider.length > 0) {
            parts.push(root.provider);
        }
        return parts.length > 0 ? parts.join(" · ") : i18n("Synced lyrics");
    }

    Plasmoid.contextualActions: [
        PlasmaCore.Action {
            text: i18n("Refetch lyrics")
            icon.name: "view-refresh"
            enabled: root.hasTrack && root.bridgeConnected && root.daemonAvailable
            onTriggered: root.refetch()
        }
    ]

    function _rgbCsvToColor(csv, fallback) {
        if (typeof csv !== "string") {
            return fallback;
        }
        var parts = csv.split(",");
        if (parts.length !== 3) {
            return fallback;
        }
        var r = Highlight.clamp(Number(parts[0]), 0, 255) / 255.0;
        var g = Highlight.clamp(Number(parts[1]), 0, 255) / 255.0;
        var b = Highlight.clamp(Number(parts[2]), 0, 255) / 255.0;
        return Qt.rgba(r, g, b, 1.0);
    }

    function _hexToColor(str, fallback) {
        var parsed = Highlight.parseColor(str);
        var h = parsed.hex;
        if (typeof h !== "string" || h.length !== 7) {
            return fallback;
        }
        var r = (parseInt(h.slice(1, 3), 16) || 0) / 255.0;
        var g = (parseInt(h.slice(3, 5), 16) || 0) / 255.0;
        var b = (parseInt(h.slice(5, 7), 16) || 0) / 255.0;
        return Qt.rgba(r, g, b, parsed.alpha);
    }

    function currentPosition() {
        var extra = 0.0;
        if (root.isPlaying && root.localAnchorMs > 0) {
            extra = Math.max(0, (Date.now() - root.localAnchorMs) / 1000.0) * root.playbackRate;
        }
        return root.localAnchorPos + extra;
    }

    function _updateHighlight(force) {
        var pos = root.currentPosition();
        root.livePosition = pos;

        if (!root.hasActiveLine || !root.activeLine) {
            if (force || root.liveQuant !== -1) {
                root.liveQuant = -1;
                root.liveSung = 0;
                root.liveProgress = 0;
            }
            return;
        }

        var nextStart = (root.nextLine && typeof root.nextLine.start === "number" && isFinite(root.nextLine.start))
            ? root.nextLine.start
            : null;
        var sung = Highlight.sungChars(root.activeLine, pos, nextStart);
        var quant = Math.floor(sung * 4);
        if (force || quant !== root.liveQuant) {
            root.liveQuant = quant;
            root.liveSung = sung;
            root.liveProgress = Highlight.lineProgress(root.activeLine, pos, nextStart);
        }
    }

    function _tick() {
        if (root._destroyed) {
            return;
        }
        root._updateHighlight(false);
    }

    function _clearState() {
        root.bridgeState = null;
        root.playbackStatus = "NoPlayer";
        root.playerName = "";
        root.lyricsStatus = "none";
        root.provider = "";
        root.wordSynced = false;
        root.trackTitle = "";
        root.trackArtist = "";
        root.trackAlbum = "";
        root.trackLength = 0.0;
        root.lyricOffset = 0.0;
        root.playbackRate = 1.0;
        root.artPath = "";
        root.accentColor = "";
        if (root.lines.length > 0) {
            root.lines = [];
        }
        root.lineIndex = -1;
        root.activeLine = null;
        root.nextLine = null;
        root.trackKey = "";
        root.structureKey = "";
        root.structureRev++;
        root.localAnchorPos = 0.0;
        root.localAnchorMs = 0.0;
        root.livePosition = 0.0;
        root.liveSung = 0.0;
        root.liveProgress = 0.0;
        root.liveQuant = -1;
    }

    function applyState(state) {
        if (root._destroyed || !state || typeof state !== "object") {
            return;
        }

        root.bridgeState = state;
        root.bridgeConnected = true;
        root.daemonAvailable = state.daemon_available !== false;
        if (typeof state.bridge_rev === "number" && isFinite(state.bridge_rev)) {
            root.bridgeRev = state.bridge_rev;
        }

        var status = state.status ? String(state.status) : "NoPlayer";
        var player = state.player ? String(state.player) : "";
        var lyrStatus = state.lyrics_status ? String(state.lyrics_status) : "none";
        var prov = state.provider ? String(state.provider) : "";
        var wordSync = Boolean(state.word_synced);
        var rate = (typeof state.rate === "number" && isFinite(state.rate)) ? state.rate : 1.0;
        var offset = (typeof state.offset === "number" && isFinite(state.offset)) ? state.offset : 0.0;

        var track = (state.track && typeof state.track === "object") ? state.track : null;
        var title = (track && track.title) ? String(track.title) : "";
        var artist = (track && track.artist) ? String(track.artist) : "";
        var album = (track && track.album) ? String(track.album) : "";
        var len = (track && typeof track.length === "number" && isFinite(track.length) && track.length > 0)
            ? track.length
            : 0.0;
        var art = (track && track.art_path) ? String(track.art_path) : (state.art_path ? String(state.art_path) : "");
        var accent = (track && track.accent_color) ? String(track.accent_color) : (state.accent_color ? String(state.accent_color) : "");

        var incomingLines = Array.isArray(state.lines)
            ? state.lines
            : ((track && Array.isArray(track.lines)) ? track.lines : []);
        var lineCount = incomingLines.length > 0
            ? incomingLines.length
            : (typeof state.line_count === "number" ? state.line_count : 0);

        var nextTrackKey = track
            ? JSON.stringify([player, artist, title, album, len])
            : "";
        var nextStructureKey = nextTrackKey + "::" + lineCount + "::" + lyrStatus + "::" + prov;

        root.playbackStatus = status;
        root.playerName = player;
        root.lyricsStatus = lyrStatus;
        root.provider = prov;
        root.wordSynced = wordSync;
        root.trackTitle = title;
        root.trackArtist = artist;
        root.trackAlbum = album;
        root.trackLength = len;
        root.lyricOffset = offset;
        root.playbackRate = rate;
        root.artPath = art;
        root.accentColor = accent;
        root.trackKey = nextTrackKey;

        // Avoid replacing the ListView model on every position/line update.
        if (nextStructureKey !== root.structureKey || incomingLines.length !== root.lines.length) {
            root.structureKey = nextStructureKey;
            root.lines = incomingLines;
            root.structureRev++;
        }

        var idx = (typeof state.line_index === "number" && isFinite(state.line_index))
            ? Math.floor(state.line_index)
            : -1;
        root.lineIndex = idx;
        if (idx >= 0 && idx < root.lines.length) {
            root.activeLine = root.lines[idx];
            root.nextLine = (idx + 1 < root.lines.length) ? root.lines[idx + 1] : (state.next_line || null);
        } else {
            root.activeLine = state.line || null;
            root.nextLine = state.next_line || null;
        }

        // Align daemon monotonic clock with QML Date.now().
        var basePos = (typeof state.position === "number" && isFinite(state.position)) ? state.position : 0.0;
        var elapsedAtBridge = 0.0;
        if (status === "Playing" &&
            typeof state.bridge_monotonic === "number" && isFinite(state.bridge_monotonic) &&
            typeof state.anchor_monotonic === "number" && isFinite(state.anchor_monotonic)) {
            elapsedAtBridge = Math.max(0, state.bridge_monotonic - state.anchor_monotonic) * rate;
        }
        root.localAnchorPos = basePos + elapsedAtBridge;
        root.localAnchorMs = Date.now();

        root._updateHighlight(true);
    }

    function _abortActivePoll() {
        root._pollToken++;
        pollTimer.stop();
        requestTimeoutTimer.stop();
        if (root._activeXhr) {
            var old = root._activeXhr;
            root._activeXhr = null;
            try {
                old.abort();
            } catch (e) {
                // Ignore abort errors during reconnect/teardown.
            }
        }
    }

    function _schedulePoll(delayMs, mode) {
        if (root._destroyed) {
            return;
        }
        pollTimer.nextMode = mode;
        pollTimer.interval = Math.max(0, delayMs);
        pollTimer.restart();
    }

    function _scheduleReconnect() {
        if (root._destroyed) {
            return;
        }
        root.bridgeConnected = false;
        root.daemonAvailable = false;
        var delay = root._backoffDelays[Math.min(root._backoffStep, root._backoffDelays.length - 1)];
        root._backoffStep = Math.min(root._backoffStep + 1, root._backoffDelays.length - 1);
        root._schedulePoll(delay, "state");
    }

    function _sendPollRequest(path, timeoutMs, isEvents) {
        if (root._destroyed) {
            return;
        }
        root._abortActivePoll();
        var token = root._pollToken;
        var xhr = new XMLHttpRequest();
        root._activeXhr = xhr;

        requestTimeoutTimer.token = token;
        requestTimeoutTimer.interval = timeoutMs;
        requestTimeoutTimer.restart();

        xhr.onreadystatechange = function() {
            if (root._destroyed || token !== root._pollToken) {
                return;
            }
            if (xhr.readyState !== XMLHttpRequest.DONE) {
                return;
            }
            requestTimeoutTimer.stop();
            if (root._activeXhr === xhr) {
                root._activeXhr = null;
            }

            if (xhr.status === 200) {
                try {
                    var payload = JSON.parse(xhr.responseText);
                    root._backoffStep = 0;
                    root.applyState(payload);
                    var nextDelay = root.bridgeRev >= 0 ? 10 : 1000;
                    root._schedulePoll(nextDelay, root.bridgeRev >= 0 ? "events" : "state");
                } catch (e) {
                    console.warn("Lerico Plasma: invalid JSON from bridge:", e);
                    root._scheduleReconnect();
                }
            } else if (isEvents && xhr.status === 204) {
                root._backoffStep = 0;
                root.bridgeConnected = true;
                root._schedulePoll(10, "events");
            } else {
                root._clearState();
                root._scheduleReconnect();
            }
        };

        try {
            xhr.open("GET", root.bridgeBaseUrl + path, true);
            xhr.send();
        } catch (e) {
            requestTimeoutTimer.stop();
            if (root._activeXhr === xhr) {
                root._activeXhr = null;
            }
            root._clearState();
            root._scheduleReconnect();
        }
    }

    function _fetchState() {
        root._sendPollRequest("/state", 6000, false);
    }

    function _pollEvents() {
        var since = root.bridgeRev >= 0 ? root.bridgeRev : -1;
        root._sendPollRequest("/events?since_rev=" + encodeURIComponent(String(since)) + "&timeout=25", 32000, true);
    }

    function _postAction(path, bodyObj) {
        if (root._destroyed || !root.bridgeConnected) {
            return;
        }
        var xhr = new XMLHttpRequest();
        root._actionXhrs.push(xhr);

        var cleanup = function() {
            var idx = root._actionXhrs.indexOf(xhr);
            if (idx >= 0) {
                root._actionXhrs.splice(idx, 1);
            }
        };

        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) {
                return;
            }
            cleanup();
            if (root._destroyed) {
                return;
            }
            if (xhr.status === 0) {
                console.warn("Lerico Plasma: POST failed for", path);
            }
        };

        try {
            xhr.open("POST", root.bridgeBaseUrl + path, true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.setRequestHeader("X-Lerico-Client", "plasma");
            xhr.send(JSON.stringify(bodyObj || {}));
        } catch (e) {
            cleanup();
            console.warn("Lerico Plasma: POST exception for", path, e);
        }
    }

    function seek(positionMs) {
        if (typeof positionMs !== "number" || !isFinite(positionMs)) {
            return;
        }
        root._postAction("/seek", { position_ms: Math.max(0, Math.round(positionMs)) });
    }

    function refetch() {
        root._postAction("/refetch", {});
    }

    onBridgePortChanged: {
        if (!root._ready || root._destroyed) {
            return;
        }
        root._abortActivePoll();
        root.bridgeRev = -1;
        root._backoffStep = 0;
        root._clearState();
        root.bridgeConnected = false;
        root.daemonAvailable = false;
        root._fetchState();
    }

    onExpandedChanged: {
        if (root.expanded && !root._destroyed) {
            root._updateHighlight(true);
        }
    }

    onColorsChanged: {
        if (!root._destroyed) {
            root._updateHighlight(true);
        }
    }

    Timer {
        id: tickTimer
        interval: 33
        repeat: true
        running: !root._destroyed && root.isPlaying && root.lyricsFound && (root.hasActiveLine || root.expanded)
        onTriggered: root._tick()
    }

    Timer {
        id: pollTimer
        property string nextMode: "state"
        repeat: false
        onTriggered: {
            if (root._destroyed) {
                return;
            }
            if (pollTimer.nextMode === "events" && root.bridgeRev >= 0) {
                root._pollEvents();
            } else {
                root._fetchState();
            }
        }
    }

    Timer {
        id: requestTimeoutTimer
        property int token: -1
        repeat: false
        onTriggered: {
            if (root._destroyed || requestTimeoutTimer.token !== root._pollToken) {
                return;
            }
            root._abortActivePoll();
            root._clearState();
            root._scheduleReconnect();
        }
    }

    Component.onCompleted: {
        root._ready = true;
        root._fetchState();
    }

    Component.onDestruction: {
        root._destroyed = true;
        tickTimer.stop();
        root._abortActivePoll();
        var list = root._actionXhrs;
        root._actionXhrs = [];
        for (var i = 0; i < list.length; i++) {
            try {
                list[i].abort();
            } catch (e) {
                // Ignore abort errors during teardown.
            }
        }
    }
}
