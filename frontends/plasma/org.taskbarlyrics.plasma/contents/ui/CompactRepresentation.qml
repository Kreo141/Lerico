import QtQuick
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import "highlight.js" as Highlight

Item {
    id: compactRoot

    readonly property bool isVertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
    readonly property bool isTopPanel: Plasmoid.location === PlasmaCore.Types.TopEdge
    readonly property bool chevronUp: compactRoot.isTopPanel === root.expanded
    readonly property var waveFractions: [0.2, 0.62, 0.9, 0.53, 0.25]

    readonly property int effectiveMaxWidth: Math.max(100, root.maxWidth)
    readonly property real desiredFontPointSize: root.fontSize > 0
        ? root.fontSize
        : Kirigami.Theme.defaultFont.pointSize

    readonly property string rawActiveText: (root.activeLine && root.activeLine.text !== undefined && root.activeLine.text !== null)
        ? String(root.activeLine.text)
        : ""
    readonly property bool hasLineText: root.hasActiveLine && compactRoot.rawActiveText.trim().length > 0
    readonly property string displayRichText: {
        if (compactRoot.hasLineText) {
            return Highlight.buildRichText(
                compactRoot.rawActiveText,
                root.liveSung,
                root.colors.sung,
                root.colors.unsung
            );
        }
        var fallback = root.lyricsFound ? "• • •" : (root.trackTitle.length > 0 ? root.trackTitle : "♪");
        return Highlight.buildRichText(fallback, 0, root.colors.sung, root.colors.unsung);
    }

    readonly property int clipContentWidth: Math.max(
        1,
        Math.min(
            Math.ceil(lyricMeasure.implicitWidth),
            compactRoot.effectiveMaxWidth
        )
    )
    readonly property int horizontalPadding: 16
    readonly property int waveWidth: 17
    readonly property int chevronSize: Math.max(10, Math.round(Kirigami.Units.iconSizes.small * 0.75))

    Layout.preferredWidth: compactRoot.isVertical
        ? -1
        : (root.inEditMode
            ? Math.min(Math.ceil(editLabel.implicitWidth) + compactRoot.horizontalPadding, compactRoot.effectiveMaxWidth)
            : (compactRoot.horizontalPadding + compactRoot.waveWidth + 6 + compactRoot.clipContentWidth + 6 + compactRoot.chevronSize))
    Layout.minimumWidth: compactRoot.isVertical ? -1 : Kirigami.Units.gridUnit * 2
    Layout.maximumWidth: compactRoot.isVertical
        ? -1
        : (compactRoot.horizontalPadding + compactRoot.waveWidth + 6 + compactRoot.effectiveMaxWidth + 6 + compactRoot.chevronSize)
    Layout.preferredHeight: compactRoot.isVertical ? Kirigami.Units.gridUnit * 2 : -1
    Layout.fillHeight: !compactRoot.isVertical
    Layout.fillWidth: compactRoot.isVertical

    implicitWidth: Layout.preferredWidth > 0 ? Layout.preferredWidth : Kirigami.Units.gridUnit * 6
    implicitHeight: compactRoot.isVertical ? Kirigami.Units.gridUnit * 2 : Kirigami.Units.iconSizes.medium

    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 2
        anchors.bottomMargin: 2
        radius: 6
        color: root.expanded
            ? Qt.rgba(1, 1, 1, 0.10)
            : (compactMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.06) : "transparent")
        Behavior on color {
            ColorAnimation { duration: 120 }
        }
    }

    // Hidden plain-text metrics helper so width stays accurate in both marquee and truncate modes.
    Text {
        id: lyricMeasure
        visible: false
        textFormat: Text.PlainText
        text: compactRoot.hasLineText
            ? compactRoot.rawActiveText
            : (root.lyricsFound ? "• • •" : (root.trackTitle.length > 0 ? root.trackTitle : "♪"))
        font.bold: root.bold
        font.pointSize: compactRoot.desiredFontPointSize
        wrapMode: Text.NoWrap
    }

    // Edit mode placeholder so the widget stays visible while configuring the panel.
    Text {
        id: editLabel
        visible: root.inEditMode
        anchors.centerIn: parent
        width: Math.min(implicitWidth, Math.max(24, parent.width - 8))
        text: compactRoot.isVertical ? "♪" : i18n("♪ Taskbar Lyrics")
        color: Kirigami.Theme.textColor
        opacity: 0.85
        font.italic: true
        font.pointSize: compactRoot.desiredFontPointSize
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    // Vertical panel compact fallback.
    Text {
        visible: !root.inEditMode && compactRoot.isVertical
        anchors.centerIn: parent
        text: "♪"
        color: root.accentTint ? root.accentQtColor : Kirigami.Theme.textColor
        font.bold: true
        font.pointSize: compactRoot.desiredFontPointSize
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    // Horizontal panel layout: 5-bar waveform + clipped karaoke lyric + chevron.
    RowLayout {
        visible: !root.inEditMode && !compactRoot.isVertical
        anchors.fill: parent
        anchors.leftMargin: 8
        anchors.rightMargin: 8
        spacing: 6

        Row {
            id: waveRow
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: compactRoot.waveWidth
            Layout.preferredHeight: 16
            spacing: 2

            Repeater {
                model: compactRoot.waveFractions
                delegate: Rectangle {
                    required property real modelData
                    required property int index

                    readonly property real animatedFraction: root.isPlaying
                        ? Highlight.clamp(modelData + 0.14 * Math.sin(root.livePosition * 5.2 + index * 1.35), 0.18, 1.0)
                        : modelData

                    width: 2
                    height: Math.max(3, Math.round(16 * animatedFraction))
                    radius: 1
                    color: root.accentQtColor
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }

        Item {
            id: textClip
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: 1
            Layout.preferredWidth: compactRoot.clipContentWidth
            clip: true

            Text {
                id: lyricText
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.RichText
                text: compactRoot.displayRichText
                font.bold: root.bold
                font.pointSize: compactRoot.desiredFontPointSize
                wrapMode: Text.NoWrap
                elide: root.overflowMode === "truncate" ? Text.ElideRight : Text.ElideNone
                width: root.overflowMode === "truncate" ? textClip.width : implicitWidth
                x: {
                    if (root.overflowMode === "marquee" &&
                        compactRoot.hasLineText &&
                        lyricText.implicitWidth > textClip.width) {
                        var shift = Highlight.clamp(root.liveProgress * 1.15 - 0.05, 0, 1);
                        return -(lyricText.implicitWidth - textClip.width) * shift;
                    }
                    return 0;
                }
            }
        }

        Kirigami.Icon {
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: compactRoot.chevronSize
            Layout.preferredHeight: compactRoot.chevronSize
            source: compactRoot.chevronUp ? "go-up-symbolic" : "go-down-symbolic"
            color: Kirigami.Theme.textColor
            opacity: 0.74
        }
    }

    MouseArea {
        id: compactMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.expanded = !root.expanded
    }
}
