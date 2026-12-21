-- Lmod's avail hook can rename or combine directories, but cannot split
-- one directory across tasks. Regroup the display entries only, keeping
-- the original module paths for resolution, loading and the spider cache.
local function read_categories(path, categories)
   local file = io.open(path .. "/.scidesktop-categories", "r")
   if not file then return end
   for line in file:lines() do
      local name, task = line:match("^([%w.+_-]+)\t([%w .+&()/_-]+)$")
      if name and #task <= 64 and not categories[name] then
         categories[name] = task:gsub("^%l", string.upper)
      end
   end
   file:close()
end

return function(blocks)
   local categories, managed, groups, labels, seen = {}, {}, {}, {}, {}
   local result = {}
   -- Keep the EESSI stack selectors on MODULEPATH for loads, but omit
   -- their directory from the application listing.
   local stackRoot = os.getenv("EESSI_MODULE_ROOT") or "/cvmfs/software.eessi.io/init/modules"
   for _, block in ipairs(blocks) do
      local path = block.mpath
      if path:match("/scidesktop%-eessi%-modules%.%w+$") or path:find("/cvmfs%-modules/")
         or path:find("/sciget%-cvmfs%-modules/") then
         read_categories(path, categories)
         managed[path] = "Other"
      elseif path:find("/sciget/modules/", 1, true) then
         managed[path] = "Local applications"
      elseif path:match("/lmod/modulefiles/Core$") then
         result[#result+1] = {mpath = "Lmod", A = block.A}
      elseif path ~= stackRoot then
         result[#result+1] = block
      end
   end

   -- A local install may also be on CVMFS. Keep the first occurrence in
   -- MODULEPATH order, with its own default and loaded markers.
   for _, block in ipairs(blocks) do
      if managed[block.mpath] then
         for _, entry in ipairs(block.A) do
            local label = categories[entry.sn] or managed[block.mpath]
            if not seen[entry.fullName] then
               if not groups[label] then
                  groups[label] = {}
                  labels[#labels+1] = label
               end
               local group = groups[label]
               group[#group+1] = entry
               seen[entry.fullName] = true
            end
         end
      end
   end
   table.sort(labels)
   for _, label in ipairs(labels) do
      result[#result+1] = {mpath = label, A = groups[label]}
   end
   return result
end
