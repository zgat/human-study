package com.zga.meridianatlas.viewer

import com.zga.meridianatlas.model.Vec3
import java.io.File
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.sqrt
import org.junit.Assert.*
import org.junit.Test

class SurfaceFocusTest {
    @Test fun checkEveryBundledSurfaceViewAgainstRealSkin() {
        val assets = listOf(File("src/main/assets"), File("app/src/main/assets")).first { it.isDirectory }
        val skin = File(assets, "models/skin-occlusion.bin").inputStream().use(SkinOccluder::readFrom)
        val text = File(assets, "content/acupoints.json").readText()
        fun vec(item: String, name: String): Vec3 {
            val values = Regex(""""$name"\s*:\s*\[([^]]+)]""").find(item)!!.groupValues[1]
                .split(',').map { it.trim().toFloat() }
            return Vec3(values[0], values[1], values[2])
        }
        val changed = mutableListOf<String>()
        val hidden = mutableListOf<String>()
        var count = 0
        val records = Regex(""""id"\s*:\s*"([^"]+-(?:left|right|midline)-\d+)"\s*,(.*?)"normalStatus"""",
            RegexOption.DOT_MATCHES_ALL).findAll(text)
        for (row in records) {
            val (id, item) = row.destructured
            if (!Regex(""""sourceSurface"\s*:\s*"FJ281[01]"""").containsMatchIn(item)) continue
            count++
            val point = vec(item, "position")
            val n = vec(item, "normal")
            val length = sqrt(n.x*n.x+n.y*n.y+n.z*n.z)
            val base = OrbitPose(point, atan2(n.x, n.z), asin((n.y/length).coerceIn(-1f, 1f)), .36f)
            val view = base.exposeSurface(n, skin)
            if (base != view) changed += id
            assertEquals(point, view.target)
            val eye = view.eye()
            assertTrue(id, n.x*(eye.x-point.x)+n.y*(eye.y-point.y)+n.z*(eye.z-point.z)>0f)
            if (skin.isOccluded(eye, point)) hidden += id
        }
        println("Surface views = $count, adjusted = $changed, blocked = $hidden")
        assertEquals(836, count)
        assertTrue(changed.containsAll(listOf("si4-left-1","si5-left-1","si4-right-1","si5-right-1")))
        assertTrue("Blocked surface views $hidden", hidden.isEmpty())
    }
}
