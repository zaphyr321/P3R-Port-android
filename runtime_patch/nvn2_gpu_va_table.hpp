#pragma once
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <vector>

// Struktur 32-byte (std430) yang dibaca langsung oleh shader GLSL
struct NvnVaRangeEntry {
    uint64_t nvn_base;   // Alamat GPU virtual asli dari game (Switch)
    uint64_t nvn_end;    // nvn_base + size
    uint64_t vk_bda;     // VkDeviceAddress asli dari vkGetBufferDeviceAddress
    uint64_t pad;        // Padding 16-byte alignment
};

class Nvn2GpuVaTranslator {
public:
    static constexpr uint32_t MAX_RANGES = 4096;

    bool init(VkDevice device, VkPhysicalDevice phys_device) {
        device_ = device;
        VkDeviceSize buf_size = sizeof(uint32_t) * 4 + sizeof(NvnVaRangeEntry) * MAX_RANGES;

        VkBufferCreateInfo bci{};
        bci.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        bci.size = buf_size;
        bci.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
        bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        if (vkCreateBuffer(device_, &bci, nullptr, &ssbo_) != VK_SUCCESS) return false;

        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device_, ssbo_, &req);

        VkPhysicalDeviceMemoryProperties mem_props{};
        vkGetPhysicalDeviceMemoryProperties(phys_device, &mem_props);
        uint32_t mem_type = UINT32_MAX;
        for (uint32_t i = 0; i < mem_props.memoryTypeCount; ++i) {
            if ((req.memoryTypeBits & (1u << i)) &&
                (mem_props.memoryTypes[i].propertyFlags &
                 (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) ==
                    (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) {
                mem_type = i;
                break;
            }
        }
        if (mem_type == UINT32_MAX) return false;

        VkMemoryAllocateFlagsInfo flags_info{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, nullptr,
                                             VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT, 0};
        VkMemoryAllocateInfo mai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &flags_info, req.size, mem_type};
        if (vkAllocateMemory(device_, &mai, nullptr, &mem_) != VK_SUCCESS) return false;

        vkBindBufferMemory(device_, ssbo_, mem_, 0);
        vkMapMemory(device_, mem_, 0, buf_size, 0, &mapped_);
        std::memset(mapped_, 0, buf_size);
        return true;
    }

    // Daftarkan rentang memori baru saat nvnMemoryPoolInitialize / nvnBufferInitialize dipanggil
    void registerRange(uint64_t nvn_gpu_addr, uint64_t size, VkBuffer vk_buf) {
        if (!nvn_gpu_addr || !size || !vk_buf) return;
        VkBufferDeviceAddressInfo ai{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, nullptr, vk_buf};
        VkDeviceAddress vk_bda = vkGetBufferDeviceAddress(device_, &ai);
        if (!vk_bda) return;

        std::lock_guard<std::mutex> lock(mtx_);
        ranges_.push_back({nvn_gpu_addr, nvn_gpu_addr + size, vk_bda, 0});
        std::sort(ranges_.begin(), ranges_.end(),
                  [](const auto& a, const auto& b) { return a.nvn_base < b.nvn_base; });
        dirty_ = true;
    }

    // Hapus rentang saat memory pool dihancurkan
    void unregisterRange(uint64_t nvn_gpu_addr) {
        std::lock_guard<std::mutex> lock(mtx_);
        ranges_.erase(std::remove_if(ranges_.begin(), ranges_.end(),
                                     [&](const auto& r) { return r.nvn_base == nvn_gpu_addr; }),
                      ranges_.end());
        dirty_ = true;
    }

    // Panggil sebelum draw/dispatch agar SSBO GPU selalu sinkron
    void flushToGpu() {
        std::lock_guard<std::mutex> lock(mtx_);
        if (!dirty_ || !mapped_) return;
        uint32_t count = static_cast<uint32_t>(std::min<size_t>(ranges_.size(), MAX_RANGES));
        auto* header = static_cast<uint32_t*>(mapped_);
        header[0] = count;
        if (count > 0) {
            std::memcpy(header + 4, ranges_.data(), count * sizeof(NvnVaRangeEntry));
        }
        dirty_ = false;
    }

    VkBuffer getSsboBuffer() const { return ssbo_; }

    void destroy() {
        if (mapped_) vkUnmapMemory(device_, mem_);
        if (ssbo_) vkDestroyBuffer(device_, ssbo_, nullptr);
        if (mem_) vkFreeMemory(device_, mem_, nullptr);
        mapped_ = nullptr;
        ssbo_ = VK_NULL_HANDLE;
        mem_ = VK_NULL_HANDLE;
    }

private:
    VkDevice device_ = VK_NULL_HANDLE;
    VkBuffer ssbo_ = VK_NULL_HANDLE;
    VkDeviceMemory mem_ = VK_NULL_HANDLE;
    void* mapped_ = nullptr;
    std::mutex mtx_;
    std::vector<NvnVaRangeEntry> ranges_;
    bool dirty_ = true;
};
