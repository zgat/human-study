package com.zga.meridianatlas.viewer

import com.zga.meridianatlas.model.Vec3
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin

/** Resolve a local view, keeping the world-space anchor and its anatomical normal untouched. */
internal fun OrbitPose.exposeSurface(normal: Vec3, skin: SkinOccluder?): OrbitPose {
    if (skin == null) return this
    fun dot(a: Vec3, b: Vec3) = a.x*b.x + a.y*b.y + a.z*b.z
    fun clear(orbit: OrbitPose, tolerance: Float): Boolean =
        !skin.isOccluded(orbit.eye(), target, tolerance)
    if (clear(this, .002f)) return this

    // Sample rings in the tangent frame of the requested pose. A medial wrist,
    // for example, looks straight into the hip along its own surface normal.
    val right = Vec3(cos(yaw), 0f, -sin(yaw))
    val up = Vec3(-sin(yaw)*sin(pitch), cos(pitch), -cos(yaw)*sin(pitch))
    val forward = Vec3(sin(yaw)*cos(pitch), sin(pitch), cos(yaw)*cos(pitch))
    var fallback: OrbitPose? = if (clear(this, .008f)) this else null
    for (degrees in 10..85 step 5) {
        val angle = Math.toRadians(degrees.toDouble()).toFloat()
        val f = cos(angle)
        val steps = if (degrees < 40) 12 else 24
        for (i in 0 until steps) {
            val phi = i * 2f * Math.PI.toFloat() / steps
            val x = sin(angle)*cos(phi)
            val y = sin(angle)*sin(phi)
            val d = Vec3(forward.x*f + right.x*x + up.x*y, forward.y*f + up.y*y,
                forward.z*f + right.z*x + up.z*y)
            if (dot(normal, d) < .06f) continue
            val trial = copy(yaw = atan2(d.x, d.z), pitch = asin(d.y.coerceIn(-1f, 1f)))
            if (!clear(trial, .008f)) continue
            if (fallback == null) fallback = trial
            if (!clear(trial, .002f)) continue
            // Leave room on both sides of the marker, not just a single grazing ray.
            val lateral = Vec3(cos(trial.yaw), 0f, -sin(trial.yaw))
            val eye = trial.eye()
            fun free(offset: Float): Boolean {
                val sample = Vec3(target.x+lateral.x*offset, target.y, target.z+lateral.z*offset)
                return !skin.isOccluded(eye, sample, .012f)
            }
            if (free(.004f) && free(-.004f)) return trial
        }
    }
    return fallback ?: this
}
