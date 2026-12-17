#pragma once
#include <vulkan/vulkan.h>
#include <cstdint>
#include <cstring>
#include <string>
#include <unordered_map>
#include <vector>
#include "miniz.h"

class SpvZipLoader {
public:
    // Dapat dipanggil berkali-kali untuk memuat beberapa file .zip (misal part1.zip dan part2.zip)
    bool addZip(const std::string& zip_path) {
        mz_zip_archive* z = new mz_zip_archive{};
        if (!mz_zip_reader_init_file(z, zip_path.c_str(), 0)) {
            delete z;
            return false;
        }
        size_t zip_idx = archives_.size();
        archives_.push_back(z);

        mz_uint num_files = mz_zip_reader_get_num_files(z);
        for (mz_uint i = 0; i < num_files; ++i) {
            mz_zip_archive_file_stat stat;
            if (!mz_zip_reader_file_stat(z, i, &stat) || stat.m_is_directory) {
                continue;
            }
            std::string name = stat.m_filename;
            size_t slash = name.find_last_of("/\\");
            if (slash != std::string::npos) name = name.substr(slash + 1);

            if (name.size() > 4 && name.substr(name.size() - 4) == ".spv") {
                std::string key = normalizeKey(name.substr(0, name.size() - 4));
                spv_map_[key] = {zip_idx, i};
            } else if (name.size() > 5 && name.substr(name.size() - 5) == ".json") {
                std::string key = normalizeKey(name.substr(0, name.size() - 5));
                json_map_[key] = {zip_idx, i};
            }
        }
        return true;
    }

    // Muat byte SPIR-V ke vector<uint32_t> berdasarkan hash (menerima "sh_xxxx" atau "xxxx")
    bool loadSpv(const std::string& hash, std::vector<uint32_t>& out_spirv) {
        auto it = spv_map_.find(normalizeKey(hash));
        if (it == spv_map_.end()) return false;

        size_t size = 0;
        void* data = mz_zip_reader_extract_to_heap(archives_[it->second.zip_idx], it->second.file_idx, &size, 0);
        if (!data || size == 0 || (size % 4) != 0) {
            if (data) mz_free(data);
            return false;
        }
        out_spirv.resize(size / 4);
        std::memcpy(out_spirv.data(), data, size);
        mz_free(data);
        return true;
    }

    // Muat metadata reflection (.json) dari dalam zip yang sama
    bool loadJson(const std::string& hash, std::string& out_json) {
        auto it = json_map_.find(normalizeKey(hash));
        if (it == json_map_.end()) return false;

        size_t size = 0;
        void* data = mz_zip_reader_extract_to_heap(archives_[it->second.zip_idx], it->second.file_idx, &size, 0);
        if (!data || size == 0) {
            if (data) mz_free(data);
            return false;
        }
        out_json.assign(static_cast<const char*>(data), size);
        mz_free(data);
        return true;
    }

    // Langsung buat VkShaderModule dari hash
    VkShaderModule createShaderModule(VkDevice device, const std::string& hash) {
        std::vector<uint32_t> spirv;
        if (!loadSpv(hash, spirv)) return VK_NULL_HANDLE;

        VkShaderModuleCreateInfo ci{};
        ci.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
        ci.codeSize = spirv.size() * sizeof(uint32_t);
        ci.pCode = spirv.data();

        VkShaderModule mod = VK_NULL_HANDLE;
        if (vkCreateShaderModule(device, &ci, nullptr, &mod) != VK_SUCCESS) {
            return VK_NULL_HANDLE;
        }
        return mod;
    }

    void close() {
        for (auto* z : archives_) {
            mz_zip_reader_end(z);
            delete z;
        }
        archives_.clear();
        spv_map_.clear();
        json_map_.clear();
    }

    ~SpvZipLoader() { close(); }

private:
    struct Entry {
        size_t zip_idx;
        mz_uint file_idx;
    };

    static std::string normalizeKey(const std::string& raw) {
        if (raw.rfind("sh_", 0) == 0) return raw;
        return "sh_" + raw;
    }

    std::vector<mz_zip_archive*> archives_;
    std::unordered_map<std::string, Entry> spv_map_;
    std::unordered_map<std::string, Entry> json_map_;
};

