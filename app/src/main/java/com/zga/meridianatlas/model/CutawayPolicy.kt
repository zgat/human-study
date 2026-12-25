package com.zga.meridianatlas.model

/** Anatomical surfaces removed by the sagittal cut; renderer clips their actual fragments. */
object CutawayPolicy {
    private val facialSurfaceNames = setOf(
        "left cornea", "right cornea", "left sclera", "right sclera",
        "left iris", "right iris", "lip", "gingiva of upper jaw", "gingiva of lower jaw",
        "external ear"
    )
    private val toothName = Regex("\\b(tooth|teeth)\\b")
    private val ocularChamberName = Regex("anterior chamber of (left|right) eyeball")
    private val insideEye = Regex("(left|right) (choroid|corona ciliaris|lens|vitreous body)|optic part of (left|right) retina")
    private val lensLigament = Regex("suspensory ligament of (left|right) lens")
    private val superficialBoneNames = setOf(
        "left major alar cartilage", "right major alar cartilage",
        "left lateral nasal cartilage", "right lateral nasal cartilage", "septal nasal cartilage",
        "body of sternum", "xiphoid process"
    )
    private val superficialTissues = setOf("fascia", "aponeurosis", "retinaculum", "dense-connective-plate")

    fun isFacialSurface(structure: AnatomyStructure): Boolean =
        structure.system == "organ" && structure.nameEn.trim().lowercase() in facialSurfaceNames

    fun outerIds(structures: List<AnatomyStructure>): Set<String> = structures.asSequence().filter {
        it.system == "skin" || it.system == "muscle" || isFacialSurface(it)
    }.map { it.id }.toSet()

    /** Meshes touching or crossing the skin in either LOD. They belong to the exposed side
     * of a cut, opposite to the skin. Keep the skull and deep viscera visible through the opening. */
    fun underSkinIds(structures: List<AnatomyStructure>): Set<String> = structures.asSequence().filter {
        when (it.system) {
            "bone" -> it.nameEn.trim().lowercase() in superficialBoneNames
            "organ" -> insideEye.matches(it.nameEn.trim().lowercase())
            "connective" -> it.tissueType in superficialTissues || lensLigament.matches(it.nameEn.trim().lowercase())
            "space" -> ocularChamberName.matches(it.nameEn.trim().lowercase())
            else -> false
        }
    }.map { it.id }.toSet()

    /** The fragment shader discards sign * worldX > 0. A hidden or translucent skin
     * must never remove the opposite half of a subcutaneous structure. */
    fun fragmentCutSign(id: String, side: Int, opaqueSkin: Boolean, outer: Set<String>,
        underSkin: Set<String>): Int = when {
        side == 0 -> 0
        id in outer -> side
        opaqueSkin && id in underSkin -> -side
        else -> 0
    }

    /** Structures allowed outside fully opaque skin; this does not enable their layer. */
    fun exteriorIds(structures: List<AnatomyStructure>): Set<String> = structures.asSequence().filter {
        it.system == "skin" || isFacialSurface(it) ||
            (it.system == "bone" && toothName.containsMatchIn(it.nameEn.lowercase()))
    }.map { it.id }.toSet()

    /**
     * A visible skin shell covers underlying tissue even when separately registered meshes
     * protrude through it. In a half view the surface cut already removes exposed-side
     * muscles; their remaining, skin-covered half must not leak through the intact shell.
     * Superficial contact meshes stay enabled and receive a complementary fragment mask.
     * Deep organs stay whole and visible through the opening. This display rule
     * changes neither source geometry nor enabled layers or anatomical registration.
     */
    fun isOccludedBySkin(id: String, opaqueSkinVisible: Boolean, halfBody: Boolean,
        skinIds: Set<String>, exteriorIds: Set<String>, cutSurfaceIds: Set<String>): Boolean =
        opaqueSkinVisible && id !in skinIds && id !in exteriorIds &&
            (!halfBody || id in cutSurfaceIds)
}
