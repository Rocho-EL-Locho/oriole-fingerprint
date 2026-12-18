// SPDX-FileCopyrightText: 2023-2024 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later
// Pixel 6 (oriole-fingerprint): the fingerprint icon sits over the sensor in the display
// (center 540/1769 of 1080x2400, diameter 226) instead of at the bottom edge. Otherwise like plasma-mobile 6.8.4.

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import org.kde.kirigami as Kirigami

Loader {
    id: root
    asynchronous: true

    property var lockScreenState

    sourceComponent: {
        if (lockScreenState.isFingerprintSupported) {
            return fingerprintIcon;
        } else {
            return scrollUpIcon;
        }
    }

    Component {
        id: scrollUpIcon

        Kirigami.Icon {
            implicitWidth: Kirigami.Units.iconSizes.small
            implicitHeight: Kirigami.Units.iconSizes.small

            Kirigami.Theme.colorSet: Kirigami.Theme.Complementary
            source: "arrow-up"
        }
    }

    Component {
        id: fingerprintIcon

        Item {
            readonly property real screenHeight: root.parent ? root.parent.height : 0
            readonly property bool portrait: root.parent && root.parent.width < screenHeight
            readonly property real diameter: portrait ? screenHeight * 226 / 2400 : Kirigami.Units.iconSizes.medium

            implicitWidth: diameter
            implicitHeight: diameter

            Rectangle {
                anchors.fill: parent
                radius: width / 2
                color: Qt.rgba(0, 0, 0, 0.45)
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.35)

                // from the bottom edge to the sensor; the icon moves along when swiping up
                transform: Translate {
                    y: portrait ? screenHeight * 1769 / 2400 - (screenHeight - Kirigami.Units.gridUnit - diameter / 2) : 0
                }

                Kirigami.Icon {
                    anchors.centerIn: parent
                    width: parent.width * 0.55
                    height: width
                    source: 'fingerprint-symbolic'
                    Kirigami.Theme.inherit: false
                    Kirigami.Theme.colorSet: Kirigami.Theme.Complementary
                }
            }
        }
    }
}
