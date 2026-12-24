package com.zga.meridianatlas.viewer

import com.zga.meridianatlas.model.ProjectionAnchor
import com.zga.meridianatlas.model.Vec3
import java.nio.ByteBuffer
import java.nio.ByteOrder

internal val ProjectionAnchor.isFascial: Boolean
    get() = id.startsWith("fascia-route:") || id.startsWith("fascial-target:")

internal fun ProjectionAnchor.isBlocked(eye: Vec3, skin: SkinOccluder?, tissue: SkinOccluder?): Boolean {
    viewSide?.let { side ->
        val dx = eye.x - position.x
        val dy = eye.y - position.y
        val dz = eye.z - position.z
        // Allow tangential views. Cull the opposite side even on an isolated sheet.
        if (dx*side.x + dy*side.y + dz*side.z < -.2f * kotlin.math.sqrt(dx*dx + dy*dy + dz*dz)) return true
    }
    return (occlusionTest && skin?.isOccluded(eye, position) == true) ||
        (isFascial && !occlusionTest && tissue?.isOccluded(eye, position, .004f) == true)
}

/** Indexed low-LOD proxies. Only the serial projection worker loads and builds these meshes. */
internal class TissueOcclusion(private val bytes: ByteArray) {
    private data class Part(val offset: Int, val components: Int)
    private val parts = mutableMapOf<String, Part>()
    private var previous: Set<String>? = null
    private var mesh: SkinOccluder? = null

    init {
        val input = ByteBuffer.wrap(bytes)
        require(input.int == 0x4d544f31) // MTO1
        val count = input.int
        require(count in 1..5000)
        var triangles = 0
        repeat(count) {
            val length = input.short.toInt()
            require(length in 1..128)
            val id = String(ByteArray(length).also { input.get(it) }, Charsets.US_ASCII)
            val size = input.int
            require(size in 1..(500_000 - triangles) && id !in parts)
            triangles += size
            parts[id] = Part(input.position(), size * 9)
            input.position(input.position() + size * 18)
        }
        require(!input.hasRemaining())
    }

    fun forVisible(ids: Set<String>): SkinOccluder? {
        if (previous == ids) return mesh
        val selected = ids.mapNotNull(parts::get)
        val vertices = FloatArray(selected.sumOf { it.components })
        val source = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        var index = 0
        for (part in selected) {
            source.position(part.offset)
            repeat(part.components) { vertices[index++] = source.short / 16000f }
        }
        mesh = if (vertices.isEmpty()) null else SkinOccluder.fromTriangles(vertices)
        previous = ids.toSet()
        return mesh
    }
}
