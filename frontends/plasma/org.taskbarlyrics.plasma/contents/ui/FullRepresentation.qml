import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import "highlight.js" as Highlight

Item {
    id: fullRoot

    readonly property int cardWidth: Math.max(300, root.overlayWidth)
    readonly property int cardHeight: Math.max(300, root.overlayHeight)
    readonly property real activeCenter: 0.435

    Layout.preferredWidth: fullRoot.cardWidth
    Layout.preferredHeight: fullRoot.cardHeight
    Layout.minimumWidth: 300
    Layout.minimumHeight: 300
    implicitWidth: fullRoot.cardWidth
    implicitHeight: fullRoot.cardHeight
    clip: true

    property bool manualScrollPaused: false
    property bool isDragging: false
    property real dragFraction: 0.0
    property string dragTrackKey: ""
    property real dragDuration: 0.0
    property bool _destroyed: false

    readonly property real seekDuration: root.trackLength > 0 ? root.trackLength : 0.0
    readonly property real currentElapsed: {
        var raw = Math.max(0, root.livePosition - root.lyricOffset);
        return fullRoot.seekDuration > 0 ? Math.min(fullRoot.seekDuration, raw) : raw;
    }
    readonly property string encodedArtSource: {
        if (!root.artPath || root.artPath.length === 0) {
            return "";
        }
        var parts = root.artPath.split("/");
        for (var i = 0; i < parts.length; i++) {
            parts[i] = encodeURIComponent(parts[i]);
        }
        return "file://" + parts.join("/");
    }

    function pauseFollowing() {
        if (fullRoot._destroyed || !root.lyricsFound) {
            return;
        }
        fullRoot.manualScrollPaused = true;
        resumeTimer.restart();
    }

    function resumeFollowing() {
        resumeTimer.stop();
        fullRoot.manualScrollPaused = false;
        fullRoot.scrollToActive(true);
    }

    function _syncSeekSlider() {
        if (fullRoot.isDragging || seekSlider.pressed) {
            return;
        }
        var frac = fullRoot.seekDuration > 0
            ? Highlight.clamp(fullRoot.currentElapsed / fullRoot.seekDuration, 0, 1)
            : 0;
        seekSlider.value = frac;
    }

    function scrollToActive(animate) {
        if (fullRoot._destroyed || fullRoot.manualScrollPaused || !lyricsView.visible) {
            return;
        }
        var idx = root.lineIndex;
        var maxY = Math.max(lyricsView.originY, lyricsView.originY + lyricsView.contentHeight - lyricsView.height);
        var targetY = lyricsView.originY;

        if (idx >= 0 && idx < lyricsView.count) {
            var item = lyricsView.itemAtIndex(idx);
            if (!item) {
                scrollAnim.stop();
                lyricsView.positionViewAtIndex(idx, ListView.Center);
                Qt.callLater(function() {
                    if (!fullRoot._destroyed && !fullRoot.manualScrollPaused) {
                        fullRoot._alignVisibleItem(idx, false);
                    }
                });
                return;
            }
            fullRoot._alignVisibleItem(idx, animate);
            return;
        }

        scrollAnim.stop();
        if (animate) {
            scrollAnim.from = lyricsView.contentY;
            scrollAnim.to = Highlight.clamp(targetY, lyricsView.originY, maxY);
            scrollAnim.start();
        } else {
            lyricsView.contentY = Highlight.clamp(targetY, lyricsView.originY, maxY);
        }
    }

    function _alignVisibleItem(idx, animate) {
        var item = lyricsView.itemAtIndex(idx);
        if (!item) {
            return;
        }
        var maxY = Math.max(lyricsView.originY, lyricsView.originY + lyricsView.contentHeight - lyricsView.height);
        var itemCenter = item.y + item.height * 0.5;
        var targetY = Highlight.clamp(itemCenter - lyricsView.height * fullRoot.activeCenter, lyricsView.originY, maxY);
        scrollAnim.stop();
        if (animate) {
            scrollAnim.from = lyricsView.contentY;
            scrollAnim.to = targetY;
            scrollAnim.start();
        } else {
            lyricsView.contentY = targetY;
        }
    }

    function _seekFromFraction(fraction) {
        if (fullRoot.seekDuration <= 0 || !root.bridgeConnected || !root.daemonAvailable) {
            return;
        }
        var positionSec = fullRoot.seekDuration * Highlight.clamp(fraction, 0, 1);
        root.seek(Math.round((positionSec + root.lyricOffset) * 1000));
        fullRoot.resumeFollowing();
    }

    // Cancel any in-flight drag seek target when track, player, or duration changes.
    Connections {
        target: root
        function onTrackKeyChanged() {
            fullRoot.dragTrackKey = "";
            fullRoot.resumeFollowing();
            fullRoot._syncSeekSlider();
        }
        function onPlayerNameChanged() {
            fullRoot.dragTrackKey = "";
        }
        function onTrackLengthChanged() {
            fullRoot.dragTrackKey = "";
            fullRoot._syncSeekSlider();
        }
        function onLineIndexChanged() {
            if (!fullRoot.manualScrollPaused) {
                Qt.callLater(function() {
                    fullRoot.scrollToActive(true);
                });
            }
        }
        function onStructureRevChanged() {
            lyricsView.contentY = lyricsView.originY;
            fullRoot.manualScrollPaused = false;
            resumeTimer.stop();
            Qt.callLater(function() {
                fullRoot.scrollToActive(false);
            });
        }
        function onLivePositionChanged() {
            fullRoot._syncSeekSlider();
        }
        function onExpandedChanged() {
            if (root.expanded) {
                fullRoot.resumeFollowing();
                fullRoot._syncSeekSlider();
                Qt.callLater(function() {
                    fullRoot.scrollToActive(false);
                });
            }
        }
    }

    Timer {
        id: resumeTimer
        interval: 3000
        repeat: false
        onTriggered: fullRoot.resumeFollowing()
    }

    NumberAnimation {
        id: scrollAnim
        target: lyricsView
        property: "contentY"
        duration: 380
        easing.type: Easing.OutCubic
    }

    // Base Focus card background.
    Rectangle {
        id: cardBg
        anchors.fill: parent
        radius: 12
        color: root.baseColor
        clip: true

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            // Header with album art, horizontal dark shade, bottom blend, track info, controls, and seek bar.
            Item {
                id: header
                Layout.fillWidth: true
                Layout.preferredHeight: 133
                clip: true

                // Fallback horizontal gradient when no album art is available.
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: "#233747" }
                        GradientStop { position: 1.0; color: "#885f55" }
                    }
                }

                Image {
                    id: artImage
                    anchors.fill: parent
                    source: fullRoot.encodedArtSource
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    smooth: true
                    visible: source.toString().length > 0 && status === Image.Ready
                }

                // Horizontal dark readability shade.
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Qt.rgba(8 / 255, 23 / 255, 36 / 255, 0.85) }
                        GradientStop { position: 1.0; color: Qt.rgba(8 / 255, 23 / 255, 36 / 255, 0.04) }
                    }
                }

                // Bottom blend into the album-tinted base color.
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 88
                    gradient: Gradient {
                        GradientStop {
                            position: 0.0
                            color: Qt.rgba(root.baseColor.r, root.baseColor.g, root.baseColor.b, 0.0)
                        }
                        GradientStop {
                            position: 1.0
                            color: root.baseColor
                        }
                    }
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.topMargin: 18
                    anchors.leftMargin: 22
                    anchors.rightMargin: 20
                    anchors.bottomMargin: 6
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 8

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            spacing: 2

                            QQC2.Label {
                                Layout.fillWidth: true
                                text: {
                                    if (!root.bridgeConnected) {
                                        return i18n("Bridge Offline");
                                    }
                                    if (!root.daemonAvailable || root.playbackStatus === "NoPlayer" || !root.hasTrack) {
                                        return i18n("Not Playing");
                                    }
                                    return root.trackTitle.length > 0 ? root.trackTitle : i18n("Unknown Title");
                                }
                                color: "#ffffff"
                                font.pixelSize: 22
                                font.bold: true
                                elide: Text.ElideRight
                                maximumLineCount: 1
                            }

                            QQC2.Label {
                                Layout.fillWidth: true
                                text: {
                                    if (!root.bridgeConnected) {
                                        return i18n("127.0.0.1:%1", root.bridgePort);
                                    }
                                    if (!root.daemonAvailable) {
                                        return i18n("Waiting for daemon…");
                                    }
                                    return root.hasTrack ? root.trackArtist : "";
                                }
                                color: Qt.rgba(1, 1, 1, 0.88)
                                font.pixelSize: 13
                                elide: Text.ElideRight
                                maximumLineCount: 1
                            }
                        }

                        QQC2.ToolButton {
                            id: refetchBtn
                            Layout.alignment: Qt.AlignTop
                            implicitWidth: 34
                            implicitHeight: 34
                            enabled: root.hasTrack && root.bridgeConnected && root.daemonAvailable
                            display: QQC2.AbstractButton.IconOnly
                            icon.name: "view-refresh"
                            icon.color: "#ffffff"
                            QQC2.ToolTip.visible: hovered
                            QQC2.ToolTip.text: i18n("Refetch lyrics")
                            onClicked: root.refetch()
                            opacity: enabled ? 1.0 : 0.45

                            background: Rectangle {
                                radius: 17
                                color: refetchBtn.hovered
                                    ? Qt.rgba(12 / 255, 25 / 255, 44 / 255, 0.90)
                                    : Qt.rgba(12 / 255, 25 / 255, 44 / 255, 0.64)
                            }
                        }

                        QQC2.ToolButton {
                            id: pinBtn
                            Layout.alignment: Qt.AlignTop
                            implicitWidth: 34
                            implicitHeight: 34
                            checkable: true
                            checked: root.pinned
                            display: QQC2.AbstractButton.IconOnly
                            Accessible.name: root.pinned ? i18n("Unpin lyrics") : i18n("Pin lyrics")
                            QQC2.ToolTip.visible: hovered
                            QQC2.ToolTip.text: root.pinned ? i18n("Unpin lyrics") : i18n("Pin lyrics")
                            onClicked: root.pinned = !root.pinned

                            contentItem: Kirigami.Icon {
                                source: "window-pin"
                                color: root.pinned ? "#142631" : "#ffffff"
                                rotation: root.pinned ? 0 : 35
                                Behavior on rotation {
                                    NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                                }
                            }

                            background: Rectangle {
                                radius: 17
                                color: root.pinned
                                    ? root.accentQtColor
                                    : (pinBtn.hovered
                                        ? Qt.rgba(12 / 255, 25 / 255, 44 / 255, 0.90)
                                        : Qt.rgba(12 / 255, 25 / 255, 44 / 255, 0.64))
                            }
                        }
                    }

                    // Seek bar row.
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        QQC2.Label {
                            Layout.minimumWidth: 34
                            text: Highlight.formatTime(
                                fullRoot.isDragging
                                    ? fullRoot.dragFraction * fullRoot.seekDuration
                                    : fullRoot.currentElapsed
                            )
                            color: "#f9f7f4"
                            font.pixelSize: 12
                            horizontalAlignment: Text.AlignLeft
                        }

                        QQC2.Slider {
                            id: seekSlider
                            Layout.fillWidth: true
                            Layout.preferredHeight: 28
                            from: 0.0
                            to: 1.0
                            value: 0.0
                            live: true
                            enabled: fullRoot.seekDuration > 0 && root.bridgeConnected && root.daemonAvailable
                            Accessible.name: i18n("Seek in track")

                            onPressedChanged: {
                                if (pressed) {
                                    fullRoot.isDragging = true;
                                    fullRoot.dragTrackKey = root.trackKey;
                                    fullRoot.dragDuration = fullRoot.seekDuration;
                                    fullRoot.dragFraction = value;
                                } else if (fullRoot.isDragging) {
                                    var sameTrack = fullRoot.dragTrackKey.length > 0 &&
                                        fullRoot.dragTrackKey === root.trackKey &&
                                        fullRoot.dragDuration === fullRoot.seekDuration;
                                    fullRoot.isDragging = false;
                                    if (sameTrack) {
                                        fullRoot._seekFromFraction(value);
                                    }
                                }
                            }

                            onMoved: {
                                if (pressed) {
                                    fullRoot.dragFraction = value;
                                } else {
                                    fullRoot._seekFromFraction(value);
                                }
                            }

                            background: Rectangle {
                                x: seekSlider.leftPadding
                                y: seekSlider.topPadding + seekSlider.availableHeight / 2 - height / 2
                                width: seekSlider.availableWidth
                                height: 4
                                radius: 2
                                color: Qt.rgba(1, 1, 1, 0.25)

                                Rectangle {
                                    width: seekSlider.visualPosition * parent.width
                                    height: parent.height
                                    radius: 2
                                    color: root.accentQtColor
                                }
                            }

                            handle: Rectangle {
                                readonly property int r: (seekSlider.hovered || seekSlider.pressed || seekSlider.activeFocus) ? 6 : 4
                                x: seekSlider.leftPadding + seekSlider.visualPosition * (seekSlider.availableWidth - width)
                                y: seekSlider.topPadding + seekSlider.availableHeight / 2 - height / 2
                                implicitWidth: r * 2
                                implicitHeight: r * 2
                                radius: r
                                color: root.accentQtColor
                                opacity: seekSlider.enabled ? 1.0 : 0.45
                            }
                        }

                        QQC2.Label {
                            Layout.minimumWidth: 34
                            text: fullRoot.seekDuration > 0 ? Highlight.formatTime(fullRoot.seekDuration) : "–:––"
                            color: "#f9f7f4"
                            font.pixelSize: 12
                            horizontalAlignment: Text.AlignRight
                        }
                    }
                }
            }

            // Lyrics viewport.
            Item {
                id: viewport
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                ListView {
                    id: lyricsView
                    anchors.fill: parent
                    anchors.leftMargin: 9
                    anchors.rightMargin: 9
                    visible: root.bridgeConnected && root.daemonAvailable && root.lyricsFound
                    model: root.lines
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: 2

                    header: Item {
                        width: lyricsView.width
                        height: Math.round(lyricsView.height * fullRoot.activeCenter)
                    }
                    footer: Item {
                        width: lyricsView.width
                        height: Math.round(lyricsView.height * (1.0 - fullRoot.activeCenter))
                    }

                    onMovementStarted: fullRoot.pauseFollowing()

                    WheelHandler {
                        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                        onWheel: function(event) {
                            event.accepted = false;
                            fullRoot.pauseFollowing();
                        }
                    }

                    delegate: Item {
                        id: rowItem
                        required property var modelData
                        required property int index

                        readonly property bool isActive: index === root.lineIndex
                        readonly property bool isPast: root.lineIndex >= 0 && index < root.lineIndex
                        readonly property string rawText: (modelData && modelData.text !== undefined && modelData.text !== null)
                            ? String(modelData.text)
                            : ""
                        readonly property string displayText: rawText.trim().length > 0 ? rawText : "• • •"
                        readonly property real startSec: (modelData && typeof modelData.start === "number" && isFinite(modelData.start))
                            ? modelData.start
                            : 0

                        width: ListView.view ? ListView.view.width : viewport.width
                        height: rowContent.implicitHeight + (rowItem.isActive ? 32 : 22)

                        Rectangle {
                            anchors.fill: parent
                            radius: 9
                            color: rowMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.08) : "transparent"
                        }

                        RowLayout {
                            id: rowContent
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 13
                            anchors.rightMargin: 13
                            spacing: 8

                            Text {
                                Layout.fillWidth: true
                                textFormat: rowItem.isActive ? Text.RichText : Text.PlainText
                                text: {
                                    if (!rowItem.isActive) {
                                        return rowItem.displayText;
                                    }
                                    if (rowItem.rawText.trim().length === 0) {
                                        return Highlight.escapeHtml(rowItem.displayText);
                                    }
                                    return Highlight.buildRichText(
                                        rowItem.rawText,
                                        root.liveSung,
                                        root.colors.sung,
                                        root.colors.unsung
                                    );
                                }
                                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                font.pixelSize: rowItem.isActive ? 22 : 17
                                font.bold: rowItem.isActive
                                color: rowItem.isActive
                                    ? "#f9f7f4"
                                    : (rowItem.isPast
                                        ? Qt.rgba(249 / 255, 247 / 255, 244 / 255, 0.57)
                                        : Qt.rgba(249 / 255, 247 / 255, 244 / 255, 0.72))
                            }

                            QQC2.Label {
                                Layout.alignment: Qt.AlignVCenter
                                visible: rowMouse.containsMouse
                                text: Highlight.formatTime(rowItem.startSec)
                                font.pixelSize: 12
                                color: "#f9f7f4"
                            }
                        }

                        MouseArea {
                            id: rowMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (root.bridgeConnected && root.daemonAvailable) {
                                    root.seek(Math.round(rowItem.startSec * 1000));
                                    fullRoot.resumeFollowing();
                                }
                            }
                        }
                    }
                }

                // Empty / status states.
                ColumnLayout {
                    anchors.centerIn: parent
                    width: parent.width - 40
                    spacing: 8
                    visible: !lyricsView.visible

                    QQC2.BusyIndicator {
                        Layout.alignment: Qt.AlignHCenter
                        running: root.bridgeConnected && root.daemonAvailable && root.lyricsStatus === "loading"
                        visible: running
                    }

                    QQC2.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        font.pixelSize: 15
                        font.bold: true
                        color: Qt.rgba(1, 1, 1, 0.80)
                        text: {
                            if (!root.bridgeConnected) {
                                return i18n("Lyrics bridge is not running");
                            }
                            if (!root.daemonAvailable) {
                                return i18n("Waiting for lyrics daemon");
                            }
                            if (root.playbackStatus === "NoPlayer" || !root.hasTrack) {
                                return i18n("No media playing");
                            }
                            if (root.lyricsStatus === "loading") {
                                return i18n("Finding lyrics…");
                            }
                            if (root.lyricsStatus === "instrumental") {
                                return i18n("♪ Instrumental");
                            }
                            return i18n("No synced lyrics available");
                        }
                    }

                    QQC2.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                        font.family: (!root.bridgeConnected || !root.daemonAvailable) ? "monospace" : Kirigami.Theme.defaultFont.family
                        color: Qt.rgba(1, 1, 1, 0.55)
                        text: {
                            if (!root.bridgeConnected) {
                                return "systemctl --user start taskbar-lyrics-bridge";
                            }
                            if (!root.daemonAvailable) {
                                return "systemctl --user start taskbar-lyrics";
                            }
                            if (root.lyricsStatus === "instrumental") {
                                return "• • •";
                            }
                            if (root.playbackStatus === "NoPlayer" || !root.hasTrack) {
                                return i18n("Start playing music in an MPRIS player");
                            }
                            return "";
                        }
                        visible: text.length > 0
                    }

                    QQC2.Button {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: 4
                        visible: root.bridgeConnected && root.daemonAvailable && root.hasTrack && root.lyricsStatus === "not_found"
                        text: i18n("Retry")
                        icon.name: "view-refresh"
                        onClicked: root.refetch()
                    }
                }

                // Top fade mask.
                Rectangle {
                    visible: lyricsView.visible
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    height: 38
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: root.baseColor }
                        GradientStop {
                            position: 1.0
                            color: Qt.rgba(root.baseColor.r, root.baseColor.g, root.baseColor.b, 0.0)
                        }
                    }
                }

                // Bottom fade mask.
                Rectangle {
                    visible: lyricsView.visible
                    anchors.bottom: parent.bottom
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: 9
                    anchors.rightMargin: 9
                    height: 50
                    gradient: Gradient {
                        GradientStop {
                            position: 0.0
                            color: Qt.rgba(root.baseColor.r, root.baseColor.g, root.baseColor.b, 0.0)
                        }
                        GradientStop { position: 1.0; color: root.baseColor }
                    }
                }

                // "Now singing" pill button shown after manual scrolling.
                QQC2.Button {
                    id: followBtn
                    visible: fullRoot.manualScrollPaused && lyricsView.visible
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 12
                    text: i18n("Now singing")
                    leftPadding: 15
                    rightPadding: 15
                    topPadding: 7
                    bottomPadding: 7
                    onClicked: fullRoot.resumeFollowing()

                    contentItem: Text {
                        text: followBtn.text
                        font.pixelSize: 12
                        font.bold: true
                        color: "#142631"
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }

                    background: Rectangle {
                        radius: 18
                        color: followBtn.hovered ? "#e1e9f0" : "#f9f7f4"
                    }
                }
            }
        }
    }

    Component.onCompleted: fullRoot._syncSeekSlider()

    Component.onDestruction: {
        fullRoot._destroyed = true;
        resumeTimer.stop();
        scrollAnim.stop();
    }
}
