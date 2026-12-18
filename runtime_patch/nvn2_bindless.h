// SPDX-License-Identifier: GPL-3.0-or-later
// P3R (NVN2): los shaders traducidos por sm86 leen texturas, samplers e imágenes por índice (handle del pool) en arrays
// bindless, fuera del set 0 de Eden:
//   set 2: binding 0..8 = SAMPLED_IMAGE por tipo de vista (1D,2D,3D,Cube,1DArray,2DArray,CubeArray,2DMS,2DMSArray);
//          binding 15 = SAMPLER
//   set 3: binding 0..14 = imágenes de almacenamiento por tipo (head.py: _IB); 9 y 14 son STORAGE_TEXEL_BUFFER
// Un solo set de cada, global, con PARTIALLY_BOUND y UPDATE_AFTER_BIND.
#pragma once
#include <vulkan/vulkan.h>

#include <cstdint>

namespace nvn::nvn2 {

// vk.cpp: el dispositivo trae runtimeDescriptorArray, partiallyBound y updateAfterBind (sampled y storage image).
extern bool g_features;
extern bool g_bda;
// DIAGNÓSTICO: primer frame de una ventana de 2 frames con traza completa (0: ninguna). Lo fija el contador de progreso al cambiar el nº de draws.
inline uint64_t g_trace_from = 0;
#define P3R_TRACE_FRAME(f) ((((f) >= 300) && ((f) < 302)) || (::nvn::nvn2::g_trace_from && (f) >= ::nvn::nvn2::g_trace_from && (f) < ::nvn::nvn2::g_trace_from + 2))  // bufferDeviceAddress activo (SPIR-V con PhysicalStorageBuffer64)

bool ensure_init();  // crea layouts, pool y sets la primera vez; false si no se puede
VkDescriptorSetLayout empty_layout();  // el set 1 cuando el shader no usa el bindless de Eden
VkDescriptorSetLayout layout2();
VkDescriptorSetLayout layout3();
void bind(VkCommandBuffer cmd, VkPipelineBindPoint bind_point, VkPipelineLayout layout);  // sets 2 y 3

uint32_t max_textures();
uint32_t max_samplers();
uint32_t max_images();

// Registro de descriptores (Texture/Sampler Pool). view_kind: binding 0..8 de arriba; kind de imagen: binding del set 3.
void update_texture(uint32_t id, int view_kind, VkImageView view);
void update_sampler(uint32_t id, VkSampler sampler);
void update_image(uint32_t id, int image_binding, VkImageView view);

}  // namespace nvn::nvn2
