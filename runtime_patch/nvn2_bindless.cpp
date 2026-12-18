// SPDX-License-Identifier: GPL-3.0-or-later
#include "nnsdk/nvn/nvn2_bindless.h"

#include <algorithm>
#include <mutex>
#include <vector>

#include "nnsdk/nvn/nvn.h"
#include "nnsdk/nvn/vk.h"

namespace nvn::nvn2 {

bool g_features = false;
bool g_bda = false;

namespace {
std::mutex g_mutex;
bool g_tried = false, g_ok = false;
VkDescriptorSetLayout g_empty = VK_NULL_HANDLE, g_l2 = VK_NULL_HANDLE, g_l3 = VK_NULL_HANDLE;
VkDescriptorPool g_pool = VK_NULL_HANDLE;
VkDescriptorSet g_set2 = VK_NULL_HANDLE, g_set3 = VK_NULL_HANDLE;
uint32_t g_tex = 0, g_smp = 0, g_img = 0;
constexpr int kTexKinds = 9;
constexpr int kImgBindings = 15;
constexpr VkShaderStageFlags kStages = VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT | VK_SHADER_STAGE_COMPUTE_BIT;

bool is_buffer_binding(int b) { return b == 9 || b == 14; }
}  // namespace

uint32_t max_textures() { return g_tex; }
uint32_t max_samplers() { return g_smp; }
uint32_t max_images() { return g_img; }
VkDescriptorSetLayout empty_layout() { return g_empty; }
VkDescriptorSetLayout layout2() { return g_l2; }
VkDescriptorSetLayout layout3() { return g_l3; }

bool ensure_init() {
    std::lock_guard lock(g_mutex);
    if (g_tried) return g_ok;
    g_tried = true;
    VkContext* c = vk();
    if (!c || !g_features) {
        NVN_LOG("nvn2: el dispositivo no ofrece descriptor indexing completo (bindless de P3R no disponible)\n");
        return false;
    }
    VkPhysicalDeviceDescriptorIndexingPropertiesEXT dip{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_INDEXING_PROPERTIES_EXT};
    VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    p2.pNext = &dip;
    vkGetPhysicalDeviceProperties2(c->gpu, &p2);
    // Los ids del pool de NVN llegan a 2^20; se reserva lo que cabe (los de más arriba no están: el juego no los usa).
    const uint32_t per_stage_img = std::min(dip.maxPerStageDescriptorUpdateAfterBindSampledImages, dip.maxDescriptorSetUpdateAfterBindSampledImages);
    g_tex = std::min<uint32_t>(65536, per_stage_img / (kTexKinds + 1));
    g_smp = std::min<uint32_t>(4096, std::min(dip.maxPerStageDescriptorUpdateAfterBindSamplers, dip.maxDescriptorSetUpdateAfterBindSamplers));
    const uint32_t store = std::min(dip.maxPerStageDescriptorUpdateAfterBindStorageImages, dip.maxDescriptorSetUpdateAfterBindStorageImages);
    g_img = std::min<uint32_t>(8192, store / (kImgBindings + 1));
    NVN_LOG("nvn2: límites update-after-bind: imágenes %u, samplers %u, storage %u -> arrays de %u texturas, %u samplers, %u imágenes\n",
            dip.maxPerStageDescriptorUpdateAfterBindSampledImages, dip.maxPerStageDescriptorUpdateAfterBindSamplers,
            dip.maxPerStageDescriptorUpdateAfterBindStorageImages, g_tex, g_smp, g_img);
    if (g_tex < 256 || g_smp < 64 || g_img < 64) {
        NVN_LOG("nvn2: límites demasiado bajos\n");
        return false;
    }

    VkDescriptorSetLayoutCreateInfo ei{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    if (vkCreateDescriptorSetLayout(c->device, &ei, nullptr, &g_empty) != VK_SUCCESS) return false;

    const VkDescriptorBindingFlagsEXT flags = VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT_EXT |
                                              VK_DESCRIPTOR_BINDING_UPDATE_AFTER_BIND_BIT_EXT |
                                              VK_DESCRIPTOR_BINDING_UPDATE_UNUSED_WHILE_PENDING_BIT_EXT;
    {  // set 2
        std::vector<VkDescriptorSetLayoutBinding> b;
        for (int k = 0; k < kTexKinds; k++) b.push_back({static_cast<uint32_t>(k), VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, g_tex, kStages, nullptr});
        b.push_back({15, VK_DESCRIPTOR_TYPE_SAMPLER, g_smp, kStages, nullptr});
        std::vector<VkDescriptorBindingFlagsEXT> f(b.size(), flags);
        VkDescriptorSetLayoutBindingFlagsCreateInfoEXT bf{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO_EXT};
        bf.bindingCount = static_cast<uint32_t>(f.size());
        bf.pBindingFlags = f.data();
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        li.pNext = &bf;
        li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT_EXT;
        li.bindingCount = static_cast<uint32_t>(b.size());
        li.pBindings = b.data();
        if (VkResult r = vkCreateDescriptorSetLayout(c->device, &li, nullptr, &g_l2); r != VK_SUCCESS) {
            NVN_LOG("nvn2: set 2: %s\n", vk_result_name(r));
            return false;
        }
    }
    {  // set 3
        std::vector<VkDescriptorSetLayoutBinding> b;
        for (int k = 0; k < kImgBindings; k++)
            b.push_back({static_cast<uint32_t>(k), is_buffer_binding(k) ? VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
                         g_img, kStages, nullptr});
        std::vector<VkDescriptorBindingFlagsEXT> f(b.size(), flags);
        VkDescriptorSetLayoutBindingFlagsCreateInfoEXT bf{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO_EXT};
        bf.bindingCount = static_cast<uint32_t>(f.size());
        bf.pBindingFlags = f.data();
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        li.pNext = &bf;
        li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT_EXT;
        li.bindingCount = static_cast<uint32_t>(b.size());
        li.pBindings = b.data();
        if (VkResult r = vkCreateDescriptorSetLayout(c->device, &li, nullptr, &g_l3); r != VK_SUCCESS) {
            NVN_LOG("nvn2: set 3: %s\n", vk_result_name(r));
            return false;
        }
    }
    const VkDescriptorPoolSize sizes[4] = {
        {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, g_tex * kTexKinds},
        {VK_DESCRIPTOR_TYPE_SAMPLER, g_smp},
        {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, g_img * (kImgBindings - 2)},
        {VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER, g_img * 2},
    };
    VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    pi.flags = VK_DESCRIPTOR_POOL_CREATE_UPDATE_AFTER_BIND_BIT_EXT;
    pi.maxSets = 2;
    pi.poolSizeCount = 4;
    pi.pPoolSizes = sizes;
    if (VkResult r = vkCreateDescriptorPool(c->device, &pi, nullptr, &g_pool); r != VK_SUCCESS) {
        NVN_LOG("nvn2: vkCreateDescriptorPool: %s\n", vk_result_name(r));
        return false;
    }
    const VkDescriptorSetLayout ls[2] = {g_l2, g_l3};
    VkDescriptorSet sets[2] = {};
    VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    ai.descriptorPool = g_pool;
    ai.descriptorSetCount = 2;
    ai.pSetLayouts = ls;
    if (VkResult r = vkAllocateDescriptorSets(c->device, &ai, sets); r != VK_SUCCESS) {
        NVN_LOG("nvn2: vkAllocateDescriptorSets: %s\n", vk_result_name(r));
        return false;
    }
    g_set2 = sets[0];
    g_set3 = sets[1];
    g_ok = true;
    NVN_LOG("nvn2: sets bindless 2 y 3 listos\n");
    return true;
}

void bind(VkCommandBuffer cmd, VkPipelineBindPoint bind_point, VkPipelineLayout layout) {
    if (!g_ok) return;
    const VkDescriptorSet sets[2] = {g_set2, g_set3};
    vkCmdBindDescriptorSets(cmd, bind_point, layout, 2, 2, sets, 0, nullptr);
}

void update_texture(uint32_t id, int view_kind, VkImageView view) {
    if (!g_ok || id >= g_tex || view_kind < 0 || view_kind >= kTexKinds || !view) return;
    VkDescriptorImageInfo ii{VK_NULL_HANDLE, view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    w.dstSet = g_set2;
    w.dstBinding = static_cast<uint32_t>(view_kind);
    w.dstArrayElement = id;
    w.descriptorCount = 1;
    w.descriptorType = VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
    w.pImageInfo = &ii;
    vkUpdateDescriptorSets(vk()->device, 1, &w, 0, nullptr);
}

void update_sampler(uint32_t id, VkSampler sampler) {
    if (!g_ok || id >= g_smp || !sampler) return;
    VkDescriptorImageInfo ii{sampler, VK_NULL_HANDLE, VK_IMAGE_LAYOUT_UNDEFINED};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    w.dstSet = g_set2;
    w.dstBinding = 15;
    w.dstArrayElement = id;
    w.descriptorCount = 1;
    w.descriptorType = VK_DESCRIPTOR_TYPE_SAMPLER;
    w.pImageInfo = &ii;
    vkUpdateDescriptorSets(vk()->device, 1, &w, 0, nullptr);
}

void update_image(uint32_t id, int image_binding, VkImageView view) {
    if (!g_ok || id >= g_img || image_binding < 0 || image_binding >= kImgBindings || !view || is_buffer_binding(image_binding)) return;
    VkDescriptorImageInfo ii{VK_NULL_HANDLE, view, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    w.dstSet = g_set3;
    w.dstBinding = static_cast<uint32_t>(image_binding);
    w.dstArrayElement = id;
    w.descriptorCount = 1;
    w.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    w.pImageInfo = &ii;
    vkUpdateDescriptorSets(vk()->device, 1, &w, 0, nullptr);
}

}  // namespace nvn::nvn2
