from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.stack_inventory import generate_stack_inventory


def test_android_manifest_and_gradle_metadata(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data = tmp_path / "data"
    manifest_dir = proj / "mobile" / "android" / "app" / "src" / "main"
    manifest_dir.mkdir(parents=True)

    (manifest_dir / "AndroidManifest.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:usesCleartextTraffic="true" android:allowBackup="false">
        <activity android:name=".MainActivity" android:exported="true" />
    </application>
    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
</manifest>
""",
        encoding="utf-8",
    )
    (proj / "mobile" / "android" / "app" / "build.gradle").write_text(
        """
android {
    namespace = "com.example.mobile"
    defaultConfig {
        applicationId "com.example.mobile"
        versionCode 42
        versionName "2.3.1"
    }
    buildTypes {
        release {
            minifyEnabled true
        }
    }
}
dependencies {
    implementation "androidx.appcompat:appcompat:1.6.1"
    testImplementation "junit:junit:4.13.2"
}
""",
        encoding="utf-8",
    )

    stack = generate_stack_inventory(proj, data)
    assert stack["summary"]["mobile_manifests_count"] == 1
    mm = stack["mobile_manifest"]
    assert mm is not None
    assert mm["package"] == "com.example.mobile"
    assert mm["versionName"] == "2.3.1"
    assert mm["versionCode"] == 42
    assert mm["usesCleartextTraffic"] is True
    assert mm["permissions_count"] == 2
    assert "android.permission.INTERNET" in mm["permissions"]
    assert any(f["rule"] == "ANDROID_CLEARTEXT_TRAFFIC" for f in mm["security_findings"])
