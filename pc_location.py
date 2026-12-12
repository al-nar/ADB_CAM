#!/usr/bin/env python3
"""One-time, local GeoClue lookup for the authenticated PC location endpoint."""

import logging
import time


LOGGER = logging.getLogger(__name__)
GEOCLUE_NAME = "org.freedesktop.GeoClue2"


def _property_value(properties, name):
    value = properties.lookup_value(name, None)
    if value is None:
        raise RuntimeError(f"The PC location service omitted {name}.")
    return value.unpack()


def get_pc_location():
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError) as error:
        raise RuntimeError(
            "The PC location service requires the system GeoClue service."
        ) from error

    try:
        return _request_pc_location(Gio, GLib)
    except GLib.Error as error:
        raise RuntimeError(f"PC location request failed: {error.message}") from error


def _request_pc_location(Gio, GLib):
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    manager = Gio.DBusProxy.new_sync(
        bus, Gio.DBusProxyFlags.NONE, None, GEOCLUE_NAME,
        "/org/freedesktop/GeoClue2/Manager",
        "org.freedesktop.GeoClue2.Manager", None,
    )
    manager_properties = Gio.DBusProxy.new_sync(
        bus, Gio.DBusProxyFlags.NONE, None, GEOCLUE_NAME,
        "/org/freedesktop/GeoClue2/Manager",
        "org.freedesktop.DBus.Properties", None,
    )
    available_accuracy = manager_properties.call_sync(
        "Get",
        GLib.Variant(
            "(ss)", ("org.freedesktop.GeoClue2.Manager", "AvailableAccuracyLevel")
        ),
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    ).get_child_value(0).get_variant().get_uint32()
    if available_accuracy == 0:
        raise RuntimeError(
            "PC location is unavailable. Enable location services on the PC "
            "or connect a supported location provider."
        )

    client_path = manager.call_sync(
        "CreateClient", None, Gio.DBusCallFlags.NONE, 5000, None
    ).get_child_value(0).get_string()
    client = Gio.DBusProxy.new_sync(
        bus, Gio.DBusProxyFlags.NONE, None, GEOCLUE_NAME, client_path,
        "org.freedesktop.GeoClue2.Client", None,
    )
    properties = Gio.DBusProxy.new_sync(
        bus, Gio.DBusProxyFlags.NONE, None, GEOCLUE_NAME, client_path,
        "org.freedesktop.DBus.Properties", None,
    )

    def set_client_property(name, value):
        properties.call_sync(
            "Set",
            GLib.Variant(
                "(ssv)",
                ("org.freedesktop.GeoClue2.Client", name, value),
            ),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )

    location_started = False
    try:
        set_client_property("DesktopId", GLib.Variant("s", "cam-rec-mirror"))
        set_client_property("RequestedAccuracyLevel", GLib.Variant("u", 6))
        client.call_sync("Start", None, Gio.DBusCallFlags.NONE, 5000, None)
        location_started = True

        deadline = time.monotonic() + 20
        location_path = "/"
        while time.monotonic() < deadline:
            location_path = properties.call_sync(
                "Get",
                GLib.Variant(
                    "(ss)", ("org.freedesktop.GeoClue2.Client", "Location")
                ),
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            ).get_child_value(0).get_variant().get_string()
            if location_path != "/":
                break
            time.sleep(0.5)
        if location_path == "/":
            raise RuntimeError(
                "The PC location service did not provide a fix. Check its "
                "permissions and location provider, then try again."
            )

        location_properties = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, GEOCLUE_NAME, location_path,
            "org.freedesktop.DBus.Properties", None,
        ).call_sync(
            "GetAll",
            GLib.Variant("(s)", ("org.freedesktop.GeoClue2.Location",)),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        ).get_child_value(0)
        latitude = _property_value(location_properties, "Latitude")
        longitude = _property_value(location_properties, "Longitude")
        accuracy = _property_value(location_properties, "Accuracy")
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise RuntimeError("The PC location service returned invalid coordinates.")
        return {
            "latitude": latitude,
            "longitude": longitude,
            "accuracy_meters": accuracy,
        }
    finally:
        if location_started:
            try:
                client.call_sync("Stop", None, Gio.DBusCallFlags.NONE, 5000, None)
            except GLib.Error as error:
                LOGGER.warning("Could not stop the temporary GeoClue client: %s", error)
        try:
            manager.call_sync(
                "DeleteClient",
                GLib.Variant("(o)", (client_path,)),
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
        except GLib.Error as error:
            LOGGER.warning("Could not remove the temporary GeoClue client: %s", error)
