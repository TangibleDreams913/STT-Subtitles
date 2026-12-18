find_package(Qt6 REQUIRED COMPONENTS Test)

qt_add_executable(tst_jsonlineparser
    tst_jsonlineparser.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.h
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.cpp
)

set_target_properties(tst_jsonlineparser PROPERTIES
    WIN32_EXECUTABLE FALSE
)

target_include_directories(tst_jsonlineparser PRIVATE
    ${PROJECT_SOURCE_DIR}/src/worker
)

target_link_libraries(tst_jsonlineparser PRIVATE
    Qt6::Core
    Qt6::Test
)

add_test(NAME tst_jsonlineparser COMMAND tst_jsonlineparser)
