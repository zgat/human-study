package com.zga.meridianatlas.viewer

import com.zga.meridianatlas.model.ProjectionAnchor
import com.zga.meridianatlas.model.Vec3
import java.io.File
import org.junit.Assert.*
import org.junit.Test

class TissueOcclusionTest {
    @Test fun posteriorAnnotationDoesNotBleedThroughAnIsolatedSheet() {
        val p = ProjectionAnchor("fascial-target:ld-tlf-left", Vec3(0f,1f,0f), occlusionTest = false,
            viewSide = Vec3(0f,0f,-1f))
        assertTrue(p.isBlocked(Vec3(0f,1f,1f), null, null))
        assertFalse(p.isBlocked(Vec3(0f,1f,-1f), null, null))
        assertFalse(p.isBlocked(Vec3(1f,1f,0f), null, null))
    }

    @Test fun realCalcaneusHidesFarSideTargetsOnlyWhileVisible() {
        val assets = listOf(File("src/main/assets"), File("app/src/main/assets")).first { it.isDirectory }
        val index = TissueOcclusion(File(assets, "models/tissue-occlusion.bin").readBytes())
        val visible = setOf("FJ3360")
        val depth = requireNotNull(index.forVisible(visible))
        assertSame(depth, index.forVisible(visible))
        val target = Vec3(-.0621f, .0313f, .0253f)
        val back = Vec3(-.0621f, .0313f, -.28f)
        val front = Vec3(-.0621f, .0313f, .36f)
        for (id in listOf("fascial-target:heel-right-posterior", "fascia-route:heel-right|1")) {
            val anchor = ProjectionAnchor(id, target, occlusionTest = false)
            assertTrue(anchor.isBlocked(front, null, depth))
            assertFalse(anchor.isBlocked(back, null, depth))
            assertFalse(anchor.isBlocked(front, null, index.forVisible(setOf("FJ3256"))))
        }
        assertNull(index.forVisible(emptySet()))
        assertFalse(ProjectionAnchor("point:heel", target, occlusionTest = false).isBlocked(front, null, depth))
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsUnrelatedMeshFormat() {
        TissueOcclusion(ByteArray(8))
    }
}
