import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami
import "highlight.js" as Highlight

KCM.SimpleKCM {
    id: configPage

    property alias cfg_maxWidth: maxWidthSpin.value
    property alias cfg_sungColor: sungColorField.text
    property alias cfg_unsungColor: unsungColorField.text
    property string cfg_overflowMode: "marquee"
    property alias cfg_hideWhenPaused: hideWhenPausedCheck.checked
    property alias cfg_fontSize: fontSizeSpin.value
    property alias cfg_bold: boldCheck.checked
    property alias cfg_overlayWidth: overlayWidthSpin.value
    property alias cfg_overlayHeight: overlayHeightSpin.value
    property alias cfg_accentTint: accentTintCheck.checked
    property alias cfg_bridgePort: bridgePortSpin.value

    function _parseSwatch(str, fallback) {
        var parsed = Highlight.parseColor(str);
        var h = parsed.hex;
        if (typeof h !== "string" || h.length !== 7) {
            return fallback;
        }
        return Qt.rgba(
            (parseInt(h.slice(1, 3), 16) || 0) / 255.0,
            (parseInt(h.slice(3, 5), 16) || 0) / 255.0,
            (parseInt(h.slice(5, 7), 16) || 0) / 255.0,
            parsed.alpha
        );
    }

    function _syncOverflowCombo() {
        var idx = overflowCombo.indexOfValue(configPage.cfg_overflowMode);
        overflowCombo.currentIndex = idx >= 0 ? idx : 0;
    }

    onCfg_overflowModeChanged: configPage._syncOverflowCombo()
    Component.onCompleted: configPage._syncOverflowCombo()

    Kirigami.FormLayout {
        QQC2.SpinBox {
            id: maxWidthSpin
            Kirigami.FormData.label: i18n("Maximum lyric width (px):")
            from: 100
            to: 1200
            stepSize: 10
            editable: true
        }

        QQC2.ComboBox {
            id: overflowCombo
            Kirigami.FormData.label: i18n("Long line behavior:")
            textRole: "label"
            valueRole: "value"
            model: [
                { label: i18n("Marquee scroll"), value: "marquee" },
                { label: i18n("Truncate with ellipsis"), value: "truncate" }
            ]
            onActivated: configPage.cfg_overflowMode = overflowCombo.currentValue
        }

        RowLayout {
            Kirigami.FormData.label: i18n("Sung text color:")
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                width: 22
                height: 22
                radius: 4
                border.width: 1
                border.color: Kirigami.Theme.disabledTextColor
                color: configPage._parseSwatch(sungColorField.text, "#ffffff")
            }

            QQC2.TextField {
                id: sungColorField
                Layout.preferredWidth: Kirigami.Units.gridUnit * 12
                placeholderText: "rgb(255,255,255)"
            }
        }

        RowLayout {
            Kirigami.FormData.label: i18n("Unsung text color:")
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                width: 22
                height: 22
                radius: 4
                border.width: 1
                border.color: Kirigami.Theme.disabledTextColor
                color: configPage._parseSwatch(unsungColorField.text, Qt.rgba(1, 1, 1, 0.45))
            }

            QQC2.TextField {
                id: unsungColorField
                Layout.preferredWidth: Kirigami.Units.gridUnit * 12
                placeholderText: "rgba(255,255,255,0.45)"
            }
        }

        QQC2.SpinBox {
            id: fontSizeSpin
            Kirigami.FormData.label: i18n("Font size in pt (0 = theme):")
            from: 0
            to: 48
            stepSize: 1
            editable: true
        }

        QQC2.CheckBox {
            id: boldCheck
            Kirigami.FormData.label: i18n("Typography:")
            text: i18n("Bold text")
        }

        QQC2.CheckBox {
            id: hideWhenPausedCheck
            Kirigami.FormData.label: i18n("Visibility:")
            text: i18n("Hide when paused")
        }

        Item {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: i18n("Focus Overlay")
        }

        QQC2.SpinBox {
            id: overlayWidthSpin
            Kirigami.FormData.label: i18n("Card width (px):")
            from: 300
            to: 600
            stepSize: 10
            editable: true
        }

        QQC2.SpinBox {
            id: overlayHeightSpin
            Kirigami.FormData.label: i18n("Card height (px):")
            from: 300
            to: 700
            stepSize: 10
            editable: true
        }

        QQC2.CheckBox {
            id: accentTintCheck
            text: i18n("Use album colors in Focus and the panel")
        }

        Item {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: i18n("Bridge Connection")
        }

        QQC2.SpinBox {
            id: bridgePortSpin
            Kirigami.FormData.label: i18n("HTTP bridge port:")
            from: 1024
            to: 65535
            stepSize: 1
            editable: true
            textFromValue: function(value) {
                return String(value);
            }
            valueFromText: function(text) {
                var n = parseInt(text, 10);
                return Number.isNaN(n) ? 41937 : n;
            }
        }
    }
}
