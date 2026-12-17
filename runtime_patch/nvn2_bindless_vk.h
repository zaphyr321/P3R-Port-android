#pragma once
#include <vulkan/vulkan.h>

// Layout Descriptor Set 2 & 3 sesuai output head.py (NVN2 Bindless P3R)
// Set 2: binding 0..8 = BLT* (SAMPLED_IMAGE), binding 15 = BLS (SAMPLER)
// Set 3: binding 0    = BLI_* (STORAGE_IMAGE)

static inline VkResult nvn2_create_bindless_layouts(
    VkDevice device,
    uint32_t max_textures,
    uint32_t max_samplers,
    uint32_t max_images,
    VkDescriptorSetLayout* out_set2_tex,
    VkDescriptorSetLayout* out_set3_img)
{
    VkDescriptorSetLayoutBinding b2[10] = {0};
    VkDescriptorBindingFlags f2[10] = {0};
    VkDescriptorBindingFlags common_flags =
        VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT |
        VK_DESCRIPTOR_BINDING_UPDATE_AFTER_BIND_BIT;

    for (uint32_t i = 0; i < 9; i++) {
        b2[i].binding = i; // 0:1D, 1:2D, 2:3D, 3:Cube, 4:1DArray, 5:2DArray, 6:CubeArray, 7:2DMS, 8:2DMSArray
        b2[i].descriptorType = VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
        b2[i].descriptorCount = max_textures;
        b2[i].stageFlags = VK_SHADER_STAGE_ALL;
        f2[i] = common_flags;
    }
    b2[9].binding = 15; // BLS[]
    b2[9].descriptorType = VK_DESCRIPTOR_TYPE_SAMPLER;
    b2[9].descriptorCount = max_samplers;
    b2[9].stageFlags = VK_SHADER_STAGE_ALL;
    f2[9] = common_flags;

    VkDescriptorSetLayoutBindingFlagsCreateInfo ext2 = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO,
        .bindingCount = 10,
        .pBindingFlags = f2
    };
    VkDescriptorSetLayoutCreateInfo ci2 = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .pNext = &ext2,
        .flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT,
        .bindingCount = 10,
        .pBindings = b2
    };
    VkResult res = vkCreateDescriptorSetLayout(device, &ci2, NULL, out_set2_tex);
    if (res != VK_SUCCESS) return res;

    VkDescriptorSetLayoutBinding b3 = {
        .binding = 0,
        .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
        .descriptorCount = max_images,
        .stageFlags = VK_SHADER_STAGE_ALL
    };
    VkDescriptorSetLayoutBindingFlagsCreateInfo ext3 = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO,
        .bindingCount = 1,
        .pBindingFlags = &common_flags
    };
    VkDescriptorSetLayoutCreateInfo ci3 = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .pNext = &ext3,
        .flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT,
        .bindingCount = 1,
        .pBindings = &b3
    };
    return vkCreateDescriptorSetLayout(device, &ci3, NULL, out_set3_img);
}
